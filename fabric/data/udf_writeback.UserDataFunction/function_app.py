"""Write-back User Data Function for the ShopPulse Fabric App (owner: DE1, issue #166).

Three functions, one write per wb.* table. Each one only EXECUTEs the DE2 procedure of its table
(sql/03_writeback_procs.sql): no inline writes, no reads of the tables.
The database connection comes from the UDF data connection `sqldbshop` (definition.json); no credentials live here.

changed_by is the signed-in user's UPN (PreferredUsername of the invocation context). It is never a parameter.
Every function returns {"saved": bool, "message": str}, the SaveResult of the app adapter (writeback.ts).
"""
import logging

import fabric.functions as fn

udf = fn.UserDataFunctions()
log = logging.getLogger(__name__)
ALIAS = "sqldbshop"
# CHECK constraints of sql/02_writeback_temporal.sql -> message for the user
RULES = {
    "ck_rp_warehouse": "Warehouse must be HAM, DOR or MUC.",
    "ck_rp_levels": "Levels must satisfy 0 <= safety stock <= reorder point <= max stock.",
    "ck_fo_qty": "Quantity must be 0 or more.",
    "ck_fo_monday": "Week start must be a Monday.",
    "ck_df_type": "Unknown flag type.",
}


def _user(ctx) -> str:
    """UPN of the signed-in caller. Refuses to write without one."""
    upn = (getattr(ctx, "executing_user", None) or {}).get("PreferredUsername")
    if not upn or not str(upn).strip():
        raise fn.UserThrownError("No signed-in user on this call, nothing was saved.")
    return str(upn).strip()


def _reason(error: Exception) -> str:
    """One readable line from a SQL error: the server message without driver prefixes or a stack trace."""
    text = str(error.args[-1] if error.args else error)
    text = text.split("]")[-1].strip() if "[SQL Server]" in text else text
    text = text.split(". (")[0].strip()
    for name, message in RULES.items():
        if name in text:
            return message
    return text or "The database rejected the value."


def _save(connection, procedure: str, params: dict, ctx) -> dict:
    changed_by = _user(ctx)
    names = list(params) + ["changed_by"]
    sql = f"EXEC {procedure} " + ", ".join(f"@{n} = ?" for n in names)
    conn = connection.connect()
    try:
        cur = conn.cursor()
        try:
            cur.execute(sql, *params.values(), changed_by)
            conn.commit()
        finally:
            cur.close()
    except Exception as e:  # noqa: BLE001 - CHECK / NOT NULL errors come back as a message, not a stack trace
        log.warning("write-back %s rejected: %s", procedure, type(e).__name__)
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001, S110 - the connection may already be gone
            pass
        return {"saved": False, "message": _reason(e)}
    finally:
        conn.close()
    return {"saved": True, "message": "Saved."}


# Fabric rejects underscores in UDF parameter names, so the parameters are camelCase (orderId = order_id, ...).
# The procedure parameters keep the column names.
@udf.connection(ALIAS, "sqldbshop")
@udf.context(argName="ctx")
@udf.function()
def delivery_flag(sqldbshop: fn.FabricSqlConnection, ctx: fn.UserDataFunctionContext,
                  orderId: str, flagType: str, comment: str) -> dict:
    return _save(sqldbshop, "wb.usp_set_delivery_flag",
                 {"order_id": orderId, "flag_type": flagType, "comment": comment or None}, ctx)


@udf.connection(ALIAS, "sqldbshop")
@udf.context(argName="ctx")
@udf.function()
def forecast_override(sqldbshop: fn.FabricSqlConnection, ctx: fn.UserDataFunctionContext,
                      categoryCode: str, warehouseCode: str, weekStart: str, overrideQty: int, reason: str) -> dict:
    return _save(sqldbshop, "wb.usp_set_forecast_override",
                 {"category_code": categoryCode, "warehouse_code": warehouseCode, "week_start": weekStart,
                  "override_qty": overrideQty, "reason": reason}, ctx)


@udf.connection(ALIAS, "sqldbshop")
@udf.context(argName="ctx")
@udf.function()
def reorder_policy(sqldbshop: fn.FabricSqlConnection, ctx: fn.UserDataFunctionContext,
                   warehouseCode: str, materialId: str, reorderPoint: int, safetyStock: int, maxStock: int,
                   note: str) -> dict:
    return _save(sqldbshop, "wb.usp_set_reorder_policy",
                 {"warehouse_code": warehouseCode, "material_id": materialId, "reorder_point": reorderPoint,
                  "safety_stock": safetyStock, "max_stock": maxStock, "note": note or None}, ctx)
