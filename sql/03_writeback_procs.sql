-- ShopPulse write-back access (same Fabric SQL Database). Owner: DE2. Contract version 1.0.0.
-- The User Data Function behind the Fabric App writes ONLY through these procedures (SPEC §4a).
-- Its database principal is a member of wb_writer, which holds EXECUTE on schema wb and nothing else.
-- The procedures and the tables share the schema owner, so ownership chaining lets them write without
-- any table permission for the caller. @changed_by is the signed-in app user's UPN, passed by the function.
-- Constraint errors (CHECK, NOT NULL) are not caught: they reach the caller as the original SQL error.
-- Re-running a call updates the row and adds one history row (system-versioned temporal tables).
-- Idempotent: safe to run repeatedly.

IF DATABASE_PRINCIPAL_ID(N'wb_writer') IS NULL CREATE ROLE wb_writer AUTHORIZATION dbo;  -- explicit owner: the default (the caller) is an Entra principal the server cannot resolve
GO

CREATE OR ALTER PROCEDURE wb.usp_set_reorder_policy
    @warehouse_code CHAR(3),
    @material_id    VARCHAR(32),
    @reorder_point  INT,
    @safety_stock   INT,
    @max_stock      INT,
    @note           NVARCHAR(400) = NULL,
    @changed_by     NVARCHAR(128)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF NULLIF(LTRIM(RTRIM(@changed_by)), N'') IS NULL THROW 50001, N'changed_by is required.', 1;
    BEGIN TRANSACTION;
    UPDATE wb.reorder_policy WITH (UPDLOCK, HOLDLOCK)
       SET reorder_point = @reorder_point, safety_stock = @safety_stock, max_stock = @max_stock,
           note = @note, changed_by = @changed_by
     WHERE warehouse_code = @warehouse_code AND material_id = @material_id;
    IF @@ROWCOUNT = 0
        INSERT wb.reorder_policy (warehouse_code, material_id, reorder_point, safety_stock, max_stock, note, changed_by)
        VALUES (@warehouse_code, @material_id, @reorder_point, @safety_stock, @max_stock, @note, @changed_by);
    COMMIT;
END;
GO

CREATE OR ALTER PROCEDURE wb.usp_set_forecast_override
    @category_code  NVARCHAR(60),
    @warehouse_code CHAR(3),
    @week_start     DATE,
    @override_qty   INT,
    @reason         NVARCHAR(400),
    @changed_by     NVARCHAR(128)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF NULLIF(LTRIM(RTRIM(@changed_by)), N'') IS NULL THROW 50001, N'changed_by is required.', 1;
    BEGIN TRANSACTION;
    UPDATE wb.forecast_override WITH (UPDLOCK, HOLDLOCK)
       SET override_qty = @override_qty, reason = @reason, changed_by = @changed_by
     WHERE category_code = @category_code AND warehouse_code = @warehouse_code AND week_start = @week_start;
    IF @@ROWCOUNT = 0
        INSERT wb.forecast_override (category_code, warehouse_code, week_start, override_qty, reason, changed_by)
        VALUES (@category_code, @warehouse_code, @week_start, @override_qty, @reason, @changed_by);
    COMMIT;
END;
GO

CREATE OR ALTER PROCEDURE wb.usp_set_delivery_flag
    @order_id   VARCHAR(32),
    @flag_type  VARCHAR(30),
    @comment    NVARCHAR(400) = NULL,
    @changed_by NVARCHAR(128)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    IF NULLIF(LTRIM(RTRIM(@changed_by)), N'') IS NULL THROW 50001, N'changed_by is required.', 1;
    BEGIN TRANSACTION;
    UPDATE wb.delivery_flag WITH (UPDLOCK, HOLDLOCK)
       SET flag_type = @flag_type, comment = @comment, changed_by = @changed_by
     WHERE order_id = @order_id;
    IF @@ROWCOUNT = 0
        INSERT wb.delivery_flag (order_id, flag_type, comment, changed_by)
        VALUES (@order_id, @flag_type, @comment, @changed_by);
    COMMIT;
END;
GO

GRANT EXECUTE ON SCHEMA::wb TO wb_writer;
GO

DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::wb TO wb_writer;
GO
