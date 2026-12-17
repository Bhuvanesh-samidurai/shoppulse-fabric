# A. Data path: code walkthrough

Part A covers everything that moves data from the shop database, the WMS and the carriers down to Gold, plus the write-back path that brings manager edits back into SQL.

- Overview of the whole system: [../01-architecture.md](../01-architecture.md). This file does not repeat it.
- Source: git snapshot `6d52c45`. Every path below is relative to the repo root at that snapshot. Line references are `path#Lx-Ly`.
- Labels used for every reason:
  - **(stated)**: the reason is written in a code comment, docstring, README, SPEC.md or docs.
  - **(inferred)**: my own reading of the code. Treat it as a hypothesis until someone confirms it.
- "Watch out" items are collected in section 13. Items that look like bugs say so.
- No code was run. Tests named here were read, not executed.

---

## 0. How the data path connects

Run order inside one micro-batch (15 minutes while live data runs, see section 6.2):

| Step | Notebook | Reads | Writes |
|---|---|---|---|
| 0 | `nb_ddl_10..40` (after every deploy) | `sql/*.sql`, `contracts/*` (through the generator) | creates all empty tables and seeds |
| 1 | `nb_ingest_events` | `lh_bronze` landing tables from Eventstream | `bronze.wms_event`, `bronze.carrier_event` |
| 2 | `nb_silver_ref` | `bronze.ref_*` | `silver.geography`, `silver.holiday` |
| 3 | `nb_silver_master` | `bronze.shop_customer/material/vendor`, `bronze.ref_category_translation` | `silver.customer`, `silver.product`, `silver.seller` |
| 4 | `nb_silver_orders` | `bronze.shop_sales_order_*`, `bronze.shop_payment` | `silver.sales_order`, `silver.order_line`, `silver.payment` |
| 5 | `nb_silver_events` | `bronze.wms_event`, `bronze.carrier_event` | `silver.wms_movement`, `silver.shipment_event` |
| 6 | `nb_silver_review` | `bronze.shop_review` + Nebius API | `silver.review`, `silver._llm_cache` |
| 7 | `nb_gold_load_dims` | Silver + Gold dims | `gold.dim_*` |
| 8 | `nb_gold_load_facts` | Silver + Gold dims | `gold.fact_*` |
| 9 | `nb_gold_load_wb` | `bronze.wb_*` | `gold.wb_*` |

Why this order (stated): `nb_silver_microbatch` runs the steps in this order and stops at the first failure (`fabric/data/nb_silver_microbatch.Notebook/notebook-content.py#L29-L31`, `#L89`). Silver ref must run before master because customer and seller check postal codes against `silver.geography` (`fabric/data/nb_silver_master.Notebook/notebook-content.py#L29-L30`). Dims must run before facts because facts look up dimension keys (`fabric/data/nb_gold_load_facts.Notebook/notebook-content.py#L29-L33`).

Two data flows reach Gold by different routes:

- The shop tables reach Bronze through SQL DB mirroring. They appear in Bronze as shortcuts (no copy), created by `nb_ddl_20_bronze`.
- WMS and carrier events reach Bronze through an Eventstream landing table, and reach Eventhouse (KQL) at the same time. Silver then reads Bronze.

---

## 1. `sql/`: the shop database and write-back schema

These three files define the Fabric SQL database `sqldb_shop`. They are plain T-SQL. The DDL notebook `nb_ddl_10_sqldb` runs them (section 7).

### 1.1 `sql/01_shop_oltp.sql`: shop OLTP tables (schema `shop`)

**Purpose:** the shop's transactional model, with readable names and the SAP equivalent in a comment (`sql/01_shop_oltp.sql#L1-L5`).

**Inputs:** none at runtime. The `generator/` replay writes rows into these tables later.
**Outputs:** schema `shop` and seven tables.

**Patterns used in every table** (stated: `sql/01_shop_oltp.sql#L4-L5`):
- Every table has a primary key, because Fabric SQL DB mirroring to OneLake requires one.
- Creation is guarded by `IF OBJECT_ID(...) IS NULL`, so the script can run many times (idempotent).
- `changed_at DATETIME2(3) ... DEFAULT SYSUTCDATETIME()` on each table. It is a technical timestamp of the last change in the database.

| Table | Key | Foreign keys | Checks | Notes | Lines |
|---|---|---|---|---|---|
| `shop.customer` | `customer_id` | none | `postal_code` is 5 digits | `customer_unique_id` is the real person (PII). `created_at` default is insert time. | `#L10-L22` |
| `shop.material` | `material_id` | none | `vat_rate` in (0.19, 0.07) | Product master, SAP MARA. Dimensions in cm/g. | `#L25-L39` |
| `shop.vendor` | `vendor_id` | none | none | Marketplace seller, SAP LFA1. | `#L42-L51` |
| `shop.sales_order_header` | `order_id` | `customer_id` to customer | warehouse in HAM/DOR/MUC; status in a fixed list | SAP VBAK. Holds the milestone timestamps (approved, handover, delivered). | `#L54-L72` |
| `shop.sales_order_item` | `order_id, item_no` | order, material, vendor | `net_price >= 0`, `freight >= 0` | SAP VBAP. `vat_rate` is stored per item. | `#L75-L92` |
| `shop.payment` | `order_id, payment_seq` | order | none (type list is only a comment) | Payment lines per order. | `#L95-L106` |
| `shop.review` | `review_id, order_id` | order | score 1 to 5 | `review_id` alone is not unique in Olist, so the key includes `order_id` (stated, `#L109`). `message` may contain PII. | `#L109-L123` |

Why the key of `review` is two columns (stated): `sql/01_shop_oltp.sql#L109`.
Why `message` is not copied to Gold (stated): `sql/01_shop_oltp.sql#L116`.

### 1.2 `sql/02_writeback_temporal.sql`: write-back tables (schema `wb`)

**Purpose:** the three tables that managers change from the Fabric App. Each one is a system-versioned temporal table, so every change keeps its history (stated: `sql/02_writeback_temporal.sql#L2-L5`).

**Inputs:** writes only through the procedures in `sql/03` (stated: `#L2`).
**Outputs:** schema `wb`, three current tables, three history tables created by SQL Server (`*_history`).

| Table | Key | Columns of note | Checks | History table | Lines |
|---|---|---|---|---|---|
| `wb.reorder_policy` | `warehouse_code, material_id` | `reorder_point`, `safety_stock`, `max_stock`, `note`, `changed_by` | `safety_stock >= 0`, `reorder_point >= safety_stock`, `max_stock >= reorder_point` (`ck_rp_levels`) | `wb.reorder_policy_history` | `#L11-L26` |
| `wb.forecast_override` | `category_code, warehouse_code, week_start` | `override_qty`, `reason`, `changed_by` | `override_qty >= 0`; `week_start` must be a Monday (`ck_fo_monday`) | `wb.forecast_override_history` | `#L29-L43` |
| `wb.delivery_flag` | `order_id` | `flag_type`, `comment`, `changed_by` | `flag_type` in INVESTIGATE, CUSTOMER_CONTACTED, CARRIER_CLAIM, RESOLVED (`ck_df_type`) | `wb.delivery_flag_history` | `#L46-L57` |

Why the Monday check uses `DATEDIFF` from 1900-01-01 (stated): `sql/02_writeback_temporal.sql#L42` says the 1900-01-01 reference date was a Monday and the check does not depend on language or `DATEFIRST`.

Why `changed_by` is a UPN and not a service principal (stated): `sql/02_writeback_temporal.sql#L19`.

### 1.3 `sql/03_writeback_procs.sql`: write-back procedures and access

**Purpose:** the only way the User Data Function writes to `wb.*` (stated: `#L2`).

| Block | What it does | Why (stated unless marked) | Lines |
|---|---|---|---|
| Role | Creates role `wb_writer` with explicit owner `dbo` | Explicit owner because the default owner is an Entra principal the server cannot resolve (`#L10`). | `#L10-L11` |
| `wb.usp_set_reorder_policy` | Checks `@changed_by` is not blank (THROW 50001). Starts a transaction. `UPDATE ... WITH (UPDLOCK, HOLDLOCK)` by key. If `@@ROWCOUNT = 0`, `INSERT`. Commit. | The update-then-insert shape is an upsert that holds a lock on the key. Locking is inferred: the code does not say why. Re-running updates the row and adds one history row (`#L6-L8`). | `#L13-L36` |
| `wb.usp_set_forecast_override` | Same shape with three key columns. | Same as above. | `#L38-L59` |
| `wb.usp_set_delivery_flag` | Same shape with `order_id`. | Same as above. | `#L61-L80` |
| Grants | `GRANT EXECUTE ON SCHEMA::wb TO wb_writer` and `DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::wb`. | The writer can only call procedures. Ownership chaining (the procedures and tables share the owner) lets the procedures write without table rights for the caller (stated, `#L3-L4`). | `#L82-L85` |

Errors: CHECK and NOT NULL errors are not caught in SQL. They reach the caller as the original SQL error (stated: `#L6`). The Python function turns them into a message (section 9).

`@changed_by` is supplied by the function from the signed-in user, never from the app (stated: `#L5`).

---

## 2. `contracts/`: data contracts (one YAML per table)

### 2.1 The pattern

Every table has one file: `contracts/<layer>/<table>.yml`. The file name must equal the table name, and the folder must equal the layer. Tests enforce this (`tests/contracts/test_contracts.py#L53-L55`).

Fields in each contract (all checked by `tests/contracts/test_contracts.py#L17-L18`):

| Field | Meaning |
|---|---|
| `table`, `version`, `owner`, `layer`, `lakehouse` | Name `layer.table`, semver version, owning agent, target lakehouse (`lh_bronze`, `lh_silver`, `lh_gold`, `lh_ml`). |
| `description`, `grain` | Human text. |
| `load` | `shortcut` (no copy, a link), `append`, `merge` or `overwrite`. |
| `source` | Where the rows come from. This text is documentation, not code. |
| `scd` | `none`, `'1'` (overwrite history) or `'2'` (keep history). Quoted in YAML so it stays a string. |
| `primary_key`, `business_key` | For facts and dims, `primary_key` is the surrogate key and `business_key` is what the MERGE matches on. |
| `foreign_keys` | Documented links to other tables. Checked by code (see section 5.3), not enforced by Delta. (inferred) |
| `unknown_member` | `true` for dims: a row with key `-1` is seeded (section 7). |
| `columns` | `name`, `type`, `nullable`, optional `description`, optional `pii: true`. |
| `constraints` | Delta CHECK constraints added to the table (`name`, `check`). |
| `partition_by`, `delta_properties` | Partition columns and Delta table properties. |
| `retention_note` | Only on shortcut and ML tables: where history lives instead. |

Rules the tests enforce (stated in `tests/contracts/test_contracts.py`):
- Types are only `string, int, bigint, tinyint, double, boolean, date, timestamp, decimal(p,s)` (`#L19`).
- Names are snake_case, with an optional leading underscore for technical columns (`#L20`).
- Key columns and partition columns exist and are NOT NULL (`#L71-L76`).
- Every `gold.dim_*` has an unknown member (`#L98-L100`).
- Every table keeps 7 days of Delta log and 2 days of deleted files (`#L22`, `#L110-L111`). Why (stated): SPEC.md section 4, F2 rules.
- Silver and Gold tables have Change Data Feed on, because Gold reads Silver incrementally (`#L112-L113`, stated).
- Bronze (not shortcut) tables carry `_ingested_at, _source, _batch_id`. Silver, Gold and ops tables carry `_updated_at, _run_id` (`#L119-L122`).
- Gold must not contain a column marked `pii` (`#L125-L127`). Stated: SPEC.md section 4a, GDPR.
- Every Gold table named in SPEC.md has a contract (`#L130-L136`).

Why contracts are first (stated): SPEC.md section 5, "Contract-first": DE2 writes the contract, the Manager approves it, then DE1 loads against it. A contract change needs a Manager-approved PR (`contracts/bronze/carrier_event.yml#L1`, `SPEC.md` section 5).

**Layers and lakehouses** (stated: `contracts/_tools/render_ddl.py#L9-L12`): Bronze in `lh_bronze`, Silver and the `ops` schema in `lh_silver`, Gold in `lh_gold`, and the four model outputs in `lh_ml`.

### 2.2 Table index

Counts: 15 Bronze, 13 Silver, 21 Gold (17 in `lh_gold`, 4 in `lh_ml`), 1 ops. Total 50. The test requires at least 40 (`tests/contracts/test_contracts.py#L42-L43`).

Each table row uses: contract file, load, key, partition, notes. Full column lists are in the YAML files.

**Bronze (`lh_bronze`, schema `dbo`)**

| Table | File | Load | Key | Partition | Notes |
|---|---|---|---|---|---|
| `bronze.wms_event` | `contracts/bronze/wms_event.yml` | append | `event_id` | `event_date` | Eventstream landing. Duplicates possible. Deduplicated in Silver. |
| `bronze.carrier_event` | `contracts/bronze/carrier_event.yml` | append | `event_id` | `event_date` | Same pattern for carriers. |
| `bronze.ref_geography_de` | `contracts/bronze/ref_geography_de.yml` | overwrite | `postal_code` | none | Source text names `pl_ref_load` (see W13). |
| `bronze.ref_holiday_de` | `contracts/bronze/ref_holiday_de.yml` | overwrite | `holiday_date, scope` | none | Same source note. |
| `bronze.ref_category_translation` | `contracts/bronze/ref_category_translation.yml` | overwrite | `category_code` | none | Portuguese to English and German. |
| `bronze.shop_customer` | `contracts/bronze/shop_customer.yml` | shortcut | `customer_id` | none | Shortcut to `shop.customer`. `customer_unique_id` and `postal_code` are `pii`. |
| `bronze.shop_material` | `contracts/bronze/shop_material.yml` | shortcut | `material_id` | none | Shortcut to `shop.material`. |
| `bronze.shop_vendor` | `contracts/bronze/shop_vendor.yml` | shortcut | `vendor_id` | none | Shortcut to `shop.vendor`. |
| `bronze.shop_sales_order_header` | `contracts/bronze/shop_sales_order_header.yml` | shortcut | `order_id` | none | Shortcut to `shop.sales_order_header`. |
| `bronze.shop_sales_order_item` | `contracts/bronze/shop_sales_order_item.yml` | shortcut | `order_id, item_no` | none | Shortcut to `shop.sales_order_item`. |
| `bronze.shop_payment` | `contracts/bronze/shop_payment.yml` | shortcut | `order_id, payment_seq` | none | Shortcut to `shop.payment`. |
| `bronze.shop_review` | `contracts/bronze/shop_review.yml` | shortcut | `review_id, order_id` | none | Shortcut to `shop.review`. `title` and `message` are `pii`. |
| `bronze.wb_reorder_policy` | `contracts/bronze/wb_reorder_policy.yml` | shortcut | `warehouse_code, material_id` | none | Shortcut to `wb.reorder_policy`. Current rows only. |
| `bronze.wb_forecast_override` | `contracts/bronze/wb_forecast_override.yml` | shortcut | `category_code, warehouse_code, week_start` | none | Shortcut to `wb.forecast_override`. |
| `bronze.wb_delivery_flag` | `contracts/bronze/wb_delivery_flag.yml` | shortcut | `order_id` | none | Shortcut to `wb.delivery_flag`. `changed_by` is `pii`. |

**Silver (`lh_silver`, schema `dbo`; `ops` in section below)**

| Table | File | Load | Key | Partition | Checks and FKs |
|---|---|---|---|---|---|
| `silver.geography` | `contracts/silver/geography.yml` | overwrite (MERGE in code) | `postal_code` | none | Check `plz_format` (`#L25`): 5 digits. |
| `silver.holiday` | `contracts/silver/holiday.yml` | overwrite | `holiday_date, scope` | none | none |
| `silver.carrier` | `contracts/silver/carrier.yml` | overwrite | `carrier_code` | none | Seeded by DDL (3 rows). |
| `silver.warehouse` | `contracts/silver/warehouse.yml` | overwrite | `warehouse_code` | none | Seeded by DDL (3 rows). |
| `silver.customer` | `contracts/silver/customer.yml` | merge | `customer_id` | none | `postal_code` to geography. `customer_pseudo_id` is the salted hash of the real id. |
| `silver.seller` | `contracts/silver/seller.yml` | merge | `seller_id` | none | `postal_code` to geography. |
| `silver.product` | `contracts/silver/product.yml` | merge | `product_id` | none | Check `vat_rate_valid`: 0.19 or 0.07. |
| `silver.sales_order` | `contracts/silver/sales_order.yml` | merge | `order_id` | none | `customer_id` to customer, `warehouse_code` to warehouse. |
| `silver.order_line` | `contracts/silver/order_line.yml` | merge | `order_id, item_no` | none | Checks `amounts_non_negative`, `gross_is_net_plus_vat`. FKs to order, product, seller. |
| `silver.payment` | `contracts/silver/payment.yml` | merge | `order_id, payment_seq` | none | `order_id` to sales_order. |
| `silver.review` | `contracts/silver/review.yml` | merge | `review_id, order_id` | none | Check `score_range`. `comment_en` is `pii`. LLM columns. |
| `silver.wms_movement` | `contracts/silver/wms_movement.yml` | merge (see W16) | `event_id` | `event_date` | FKs to warehouse and product. |
| `silver.shipment_event` | `contracts/silver/shipment_event.yml` | merge (see W16) | `event_id` | `event_date` | FKs to sales_order and carrier. |

**Ops (`lh_silver`, schema `ops`)**

| Table | File | Load | Key | Notes |
|---|---|---|---|---|
| `ops.run_log` | `contracts/ops/run_log.yml` | append | `run_id, target_table` | One row per load per table. Written by every DE1 notebook. Holds the watermarks used by incremental loads. |

**Gold (`lh_gold`, schema `dbo`)**

| Table | File | scd | Load | Key | Notes |
|---|---|---|---|---|---|
| `gold.dim_carrier` | `contracts/gold/dim_carrier.yml` | 1 | merge | `carrier_key` (business `carrier_code`) | Unknown member. |
| `gold.dim_geography` | `contracts/gold/dim_geography.yml` | 1 | merge | `geography_key` (business `postal_code`) | Unknown member. |
| `gold.dim_seller` | `contracts/gold/dim_seller.yml` | 1 | merge | `seller_key` (business `seller_id`) | `geography_key` to dim_geography. |
| `gold.dim_warehouse` | `contracts/gold/dim_warehouse.yml` | 1 | merge | `warehouse_key` (business `warehouse_code`) | `geography_key` to dim_geography. |
| `gold.dim_customer` | `contracts/gold/dim_customer.yml` | 2 | merge | `customer_key` (business `customer_pseudo_id`) | Tracked: geography, region, first order date. |
| `gold.dim_product` | `contracts/gold/dim_product.yml` | 2 | merge | `product_key` (business `product_id`) | Tracked: category, weight, volume, VAT rate. |
| `gold.dim_date` | `contracts/gold/dim_date.yml` | none | overwrite | `date_key` | Calendar 2016-01-01 to 2030-12-31. Holiday source note is stale (W12). |
| `gold.dim_time` | `contracts/gold/dim_time.yml` | none | overwrite | `time_key` | 1440 rows, one per minute. |
| `gold.fact_order_line` | `contracts/gold/fact_order_line.yml` | none | merge | `order_line_key` (business `order_id, item_no`) | Grain: one order item. Seven FKs to dims. |
| `gold.fact_payment` | `contracts/gold/fact_payment.yml` | none | merge | `payment_key` (business `order_id, payment_seq`) | |
| `gold.fact_delivery` | `contracts/gold/fact_delivery.yml` | none | merge | `delivery_key` (business `order_id`) | Accumulating snapshot per order. |
| `gold.fact_return` | `contracts/gold/fact_return.yml` | none | merge | `return_key` (business `event_id`) | Return receipts only. |
| `gold.fact_review` | `contracts/gold/fact_review.yml` | none | merge | `review_key` (business `review_id, order_id`) | No free text. |
| `gold.fact_stock_snapshot` | `contracts/gold/fact_stock_snapshot.yml` | none | merge | `snapshot_date_key, warehouse_key, product_key` | Partitioned by `snapshot_date_key`. Version 1.1.0 (only table not at 1.0.0). |
| `gold.wb_reorder_policy` | `contracts/gold/wb_reorder_policy.yml` | none | overwrite (merge in code) | `warehouse_code, material_id` | No `changed_by` (personal data). Check `levels_ordered`. |
| `gold.wb_forecast_override` | `contracts/gold/wb_forecast_override.yml` | none | overwrite (merge in code) | `category_code, warehouse_code, week_start` | No `changed_by`. Check `override_qty_not_negative`. |
| `gold.wb_delivery_flag` | `contracts/gold/wb_delivery_flag.yml` | none | overwrite (merge in code) | `order_id` | No `changed_by`. Check `flag_type_values`. |

**Gold model outputs (`lh_ml`, owner DS; created by `nb_ddl_40_gold`, shortcut into `lh_gold`)**

| Table | File | Key | Notes |
|---|---|---|---|
| `gold.pred_delivery_delay` | `contracts/gold/pred_delivery_delay.yml` | `delivery_key` | Score per order. Checks on probability range, scoring stage and risk band. Out of scope for this part (DS notebooks). |
| `gold.pred_demand_forecast` | `contracts/gold/pred_demand_forecast.yml` | `forecast_date_key, category_en, warehouse_key` | 28-day forecast. Out of scope. |
| `gold.rec_carrier` | `contracts/gold/rec_carrier.yml` | `region_code, carrier_key` | Out of scope. |
| `gold.rec_reorder` | `contracts/gold/rec_reorder.yml` | `warehouse_key, product_id` | Out of scope. |

Note on gold `load: overwrite` in the contract but `merge` in code: the code writes compare-MERGE rows and deletes missing ones. This is the same end result as overwrite for `wb_*` and is explained in the code header (`fabric/data/nb_gold_load_wb.Notebook/notebook-content.py#L8-L9`, stated).

### 2.3 `contracts/_tools/render_ddl.py`: contract to DDL notebooks

**Purpose:** turns the contracts and `sql/*.sql` into four Fabric notebooks. The notebooks are generated, never edited by hand, so a contract and its DDL cannot drift (stated: `contracts/_tools/render_ddl.py#L1-L7`).

**Inputs:** every `contracts/**/*.yml`, every `sql/*.sql`.
**Outputs:** `fabric/data/nb_ddl_10_sqldb.Notebook/`, `nb_ddl_20_bronze.Notebook/`, `nb_ddl_30_silver.Notebook/`, `nb_ddl_40_gold.Notebook/`. Each has `notebook-content.py` and `.platform`.

**Usage** (stated `#L3-L4`): `python contracts/_tools/render_ddl.py` writes the files. `--check` exits 1 if committed notebooks are stale. `tests/contracts/test_ddl_rendered.py#L9-L12` runs `--check`.

**Run order after deploy** (stated `#L7-L8`, `#L9-L12`): CD runs `nb_ddl_*` in name order.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Module docstring | `#L1-L13` | Usage, the four notebooks and their purpose. | (stated) |
| Imports and paths | `#L14-L26` | `ROOT` is two folders up from the script. | (inferred) |
| `NOTEBOOKS` map | `#L27-L32` | Maps layer to notebook name and description: `sqldb`, `bronze`, `silver`, `gold`. | (stated) |
| `NS` | `#L33` | Fixed UUID namespace. Each notebook gets a stable `logicalId` from `uuid5(NS, name)`. | Stable IDs so Fabric Git sync does not see a new item each time (inferred). |
| `load_contracts()` | `#L36-L37` | Reads every contract file in sorted order. | (inferred) |
| `table_spec(d)` | `#L40-L55` | Turns one contract into a plain dict: schema is `ops` for ops and `dbo` otherwise; columns as `[name, type, nullable]`; Delta properties as strings (bools become `true`/`false`); constraints as `{name: check}`. | Plain data is written into the notebook as JSON (inferred). |
| `sql_batches()` | `#L58-L65` | Splits each `sql/*.sql` file on lines that are only `GO`. Drops comment-only lines. Empty batches are skipped. | `GO` is a client-side separator, not SQL, so it must be split by the tool (inferred). |
| `HEADER`, `CELL_META`, `cell()` | `#L69-L90` | Fabric notebook source format: `# CELL` and `# METADATA` markers. | Format required by Fabric (inferred). |
| `COMMON` | `#L93-L189` | Code shared by bronze, silver and gold notebooks: `fabric()` (REST call with the Fabric token, `#L113-L118`), `item_id()` (finds an item by name in the workspace, `#L121-L125`), `table_path()` (OneLake path, `#L131-L135`), **`ensure_table()`** (`#L138-L169`), **`append_rows()`** (`#L172-L184`), `finish()` (prints a JSON summary, `#L187-L188`). | |
| `ensure_table()` | `#L138-L169` | Creates the Delta table if it is missing, with partition columns and table properties (`#L148`). If it exists: adds missing nullable columns, raises if a new column is NOT NULL (`#L153-L154`), sets Delta properties that differ (`#L158-L163`). Then adds each CHECK constraint that is not already present by name (`#L164-L168`). Never drops anything (stated, `#L139`). | Never drops: stated in docstring. Add-only evolution is the schema rule (stated: SPEC section 4a, "contract tests fail on drift"). |
| `append_rows()` | `#L172-L184` | Inserts seed rows. `only_if_empty` skips the insert when a non-`-1` row exists (`#L176-L179`). | Keeps seeds from being written twice (inferred). |
| `UNKNOWN` block | `#L191-L216` | `DEFAULTS` per type (strings become `unknown`, ints become `-1`, dates become 1900-01-01). `unknown_row()` builds the `-1` row and, for SCD2, sets `valid_to = 9999-12-31`, `is_current = true`, `row_hash = 'unknown'`. `ensure_unknown_member()` inserts it only if missing. | Every dim needs a `-1` row so facts never have a NULL key (stated: contracts/gold `unknown_member`, and `test_contracts.py#L98-L100`). |
| `CALENDAR` block | `#L218-L267` | `easter()` (anonymous Gregorian algorithm, `#L219-L228`), `national_holidays()` (German holidays incl. Easter-relative days, `#L231-L235`), `black_friday()` (Friday after US Thanksgiving, `#L238-L241`), `dim_date_rows()` (one row per day, flags for weekend, holiday, Black Friday week and Q4 peak, `#L244-L259`), `dim_time_rows()` (1440 rows, `#L262-L266`). | The dim_date holiday list comes from this code, not from `silver.holiday` (W12). Black Friday rule and Q4 window are (inferred) from the code. |
| `SQLDB` template | `#L269-L321` | Notebook for `sqldb_shop`: finds the database by name (`#L283-L285`), connects with `connect()` (`#L289-L309`), runs every batch (`#L314-L315`), prints the tables created (`#L316-L319`). | |
| `connect()` | `#L289-L309` | Retries the login with backoff up to 240 s. Reason: the SQL database pauses with its capacity and refuses logins while it wakes (stated: `#L290-L291`, issue #19). | (stated) |
| `SHORTCUTS` template | `#L323-L344` | For each Bronze shortcut, creates a OneLake shortcut in `lh_bronze` `Tables/dbo/<name>` that points to `sqldb_shop` `Tables/<schema>/<table>`. Skips existing names. Retries 10 times, 30 s apart, because the mirror may still be copying a new table (stated: `#L334`). | |
| `ML_SHORTCUTS` template | `#L347-L358` | Creates shortcuts in `lh_gold` for each `lh_ml` table. | (inferred from name) |
| `notebook(layer, specs, extra)` | `#L361-L398` | Assembles one notebook. `sqldb`: only the batches. `bronze`: common code, `ensure_table` for specs, then `SHORTCUTS`. `silver`: common code, `ensure_table`, then seeds warehouse (HAM, DOR, MUC) and carrier (DHL, DPD, HERMES) with `only_if_empty` (`#L373-L385`). `gold`: unknown members for every `unknown_member` table, dim_date and dim_time seeds (`#L387-L394`), then ML shortcuts (`#L395-L396`). Ends with `finish()`. | |
| `platform()` | `#L401-L406` | Writes the Fabric `.platform` metadata file for each notebook. | |
| `render()` | `#L409-L425` | Loads contracts. Shortcut contracts go to a name-to-path map and are not created as tables (`#L415-L417`). Ops contracts go to the silver notebook (`#L418`). Returns the file contents to write. | |
| `main()` | `#L428-L442` | `--check` lists stale files and exits 1, otherwise writes them. | |

**What each generated notebook does** (in plain words):

| Notebook | Creates | Seeds or links |
|---|---|---|
| `nb_ddl_10_sqldb` | Schemas `shop` and `wb`, all tables and procedures in `sql/*.sql`, role `wb_writer` and its grants. | None. |
| `nb_ddl_20_bronze` | 5 Bronze tables: `wms_event`, `carrier_event`, `ref_geography_de`, `ref_category_translation`, `ref_holiday_de`. | 10 shortcuts: 7 `shop_*` and 3 `wb_*`. |
| `nb_ddl_30_silver` | 13 Silver tables and `ops.run_log`. | Seeds 3 warehouses and 3 carriers, only if empty. |
| `nb_ddl_40_gold` | 17 Gold tables in `lh_gold` and 4 model tables in `lh_ml`. | Unknown member row for 8 dims. `dim_date` (2016 to 2030) and `dim_time` (1440 rows) if empty. 4 shortcuts from `lh_gold` to `lh_ml`. |

I did not diff the committed notebooks against a fresh render (see section 14).

---

## 3. Eventhouse, KQL database and Eventstreams

### 3.1 `kql/README.md`

**Purpose:** human notes for the Eventhouse schema (`kql/README.md#L1-L3`).

- Schema lives with the item, in `fabric/data/kqldb_shoppulse.KQLDatabase/DatabaseSchema.kql` (`#L3`). fabric-cicd applies it on every deploy (stated).
- Table table in the README (`#L5-L8`): `wms_event` and `carrier_event`, 3-day retention, 1-day hot cache. Same columns as the Bronze contracts, without the `_` metadata columns (stated).
- Streaming ingestion is on. Eventstreams write with `ProcessedIngestion` in about 30 seconds (`#L10`, stated).
- Allowed commands: `.create-merge table`, `.alter table ... policy`, ingestion mappings. The short form `softdelete = 3d` is rejected; use the JSON policy (`#L11`, stated).
- `fn_orders_anomalies` (issue #95) is described in section 3.2 (`#L12-L16`).
- Test injection (feature workspaces only) (`#L17-L19`): the generator writes synthetic PICK events with order ids starting `INJ-`, so Silver defers them. Each run appends to `tests/pipelines/fixtures/anomaly_injections.csv`.
- Querying: the engine-level database name is the KQL database **item ID**, not the display name (`#L20`, stated). The eventstream definitions use the same ID (section 3.4).

### 3.2 `fabric/data/kqldb_shoppulse.KQLDatabase/DatabaseSchema.kql`

Read as blocks (line numbers in the file):

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header comment | `#L1` | Owner DE1. F2 rules: 3-day retention, 1-day hot cache. | (stated) |
| `wms_event` table | `#L2` | Creates with 10 columns: `event_id, event_type, event_ts, warehouse_code, order_id, item_no, material_id, quantity, reason_code, event_date`. | Columns match the Bronze contract (stated, kql/README.md#L7). |
| `carrier_event` table | `#L3` | Creates with 9 columns: `event_id, tracking_id, order_id, carrier_code, status, event_ts, postal_code, delay_reason, event_date`. | Same. |
| Retention | `#L4-L5` | `SoftDeletePeriod` 3 days, `Recoverability` disabled, on both tables. | F2 rule (stated: `#L1`, SPEC section 4). |
| Hot cache | `#L6-L7` | `caching hot = 1d` on both. | F2 rule (stated). |
| Streaming ingestion | `#L8-L9` | Enables streaming ingestion on both tables. | Needed for the Eventstream `ProcessedIngestion` destination (inferred). |
| `fn_orders_anomalies` | `#L10-L18` | Function with two parameters: `lookback` (default 6h) and `threshold` (default 2.5). See below. | Stated in kql/README.md#L12-L16 and in the docstring (`#L10`). |

Column types: `event_date` is `datetime` here, but the contract says `date` (W14).

**What `fn_orders_anomalies` does** (`#L11-L17`):
1. `upto` (`#L11`): the end of the window is the latest PICK event, rounded up to the next minute. It does not use `now()`. (stated: kql/README.md#L15, "so it also works while the replayer runs on virtual time")
2. Filters PICK events inside `[upto - lookback, upto)` (`#L13`).
3. `make-series` builds one series per warehouse: distinct `order_id` count per minute, zero-filled (`#L14`). The README says "orders" means PICK orders, because orders reach Gold through the SQL mirror, not through this table (stated, kql/README.md#L13).
4. `series_decompose_anomalies` splits each series into baseline and residual and flags spikes (+1) and drops (-1) (`#L15`). The output field `flag` is -1 drop, 0 normal, 1 spike (stated: `#L10`).
5. `mv-expand` turns the series back into rows (`#L16`) and `project` picks the output columns (`#L17`): `ts, warehouse_code, orders, baseline, score, flag`.

Why each design choice (stated unless marked): the window end is the latest event time, not wall-clock time (kql/README.md#L15). The detector runs per warehouse (`by warehouse_code`, `#L14`) so one warehouse's spike does not hide another's (inferred).

### 3.3 Eventhouse and KQL database properties

| File | Content | Note |
|---|---|---|
| `fabric/data/eh_shoppulse.Eventhouse/EventhouseProperties.json` | `{}` (`#L1`). | All settings are on the database. |
| `fabric/data/kqldb_shoppulse.KQLDatabase/DatabaseProperties.json` | `databaseType` ReadWrite, a parent Eventhouse reference, OneLake caching period P1D and OneLake standard storage period P3D (`#L1-L6`). | The parent Eventhouse ID is a fixed value in the file. Nothing in this file says fabric-cicd rewrites it (inferred gap). The Eventstream files do say their IDs are rewritten per environment (stated: `tests/pipelines/test_generator.py#L289-L290`). |

The Eventhouse `.platform` file names it `eh_shoppulse` and says it is the real-time hot path for WMS and carrier events (`fabric/data/eh_shoppulse.Eventhouse/.platform#L6`, stated).

### 3.4 Eventstreams `es-wms` and `es-carrier`

The two Eventstream files have the same structure (`fabric/data/es-wms.Eventstream/eventstream.json` and `fabric/data/es-carrier.Eventstream/eventstream.json`):

| Block | Lines (both files) | What it does |
|---|---|---|
| `sources` | `#L3-L9` | One custom endpoint named `ReplayerEndpoint`. The replayer in `generator/` pushes events into it. |
| `streams` | `#L10-L20` | One default stream (`es-wms-stream` or `es-carrier-stream`) fed by the endpoint. |
| `destinations`, Lakehouse | `#L23-L46` | Writes JSON to `lh_bronze` table `dbo.landing_wms_event` (or `landing_carrier_event`). Batches of at least 100000 rows or 120 seconds (`#L37-L38`). |
| `destinations`, Eventhouse | `#L47-L68` | Writes the same stream to the KQL table `wms_event` (or `carrier_event`) with `dataIngestionMode: ProcessedIngestion`. |

Why two destinations (stated): SPEC section 3 has the Eventstream feed Bronze and Eventhouse together, and the hot path is 7 days in SPEC and 3 days in the F2 rules (`kql/README.md#L10`, `SPEC.md` section 3).

Why `landing_*` tables and not `wms_event` directly (inferred from the code): the landing table is raw, and `nb_ingest_events` types and deduplicates it into the contract table (section 4.1). The test checks the names (`tests/pipelines/test_generator.py#L291`).

The workspace IDs are all zeros on purpose so that fabric-cicd can rewrite them per environment (`#L33`, `#L57`; stated in `tests/pipelines/test_generator.py#L289-L290`).

The two `.platform` files give the display name and owner text (`es-wms.Eventstream/.platform#L5-L6`). Eventstream names use hyphens (`es-wms`), but the contracts use underscores in their text (W15).

---

## 4. Bronze ingest notebooks

### 4.1 `fabric/data/nb_ingest_events.Notebook/notebook-content.py`

**Purpose:** micro-batch from the Eventstream landing tables into `bronze.wms_event` and `bronze.carrier_event` (stated: header `#L13-L21`).

**Inputs:** `lh_bronze/Tables/dbo/landing_wms_event`, `landing_carrier_event`; watermark rows in `ops.run_log` in `lh_silver`.
**Outputs:** `lh_bronze/Tables/dbo/wms_event`, `carrier_event`; `_quarantine_<table>` for bad rows; one `ops.run_log` row per table.

Header promises, each one checked against the code below (all stated):
- Incremental from the last succeeded watermark minus 10 minutes (`#L16-L17`).
- Typed to the contract (`#L18`).
- Bad rows to quarantine (`#L20`).
- MERGE inserts only new event IDs, so replays are no-ops (`#L21`).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Imports | `#L22-L27` | `datetime`, `uuid`, `notebookutils`, `DeltaTable`, `pyspark` functions. | |
| Run ID and environment | `#L29-L31` | `evt-<UTC time>-<6 hex>`. Reads `env_name` from the Variable Library (`vl_shoppulse`). | Run ID format is inferred from the naming pattern used across notebooks. |
| Flow list | `#L32` | Two flows: `("wms_event", "es-wms")`, `("carrier_event", "es-carrier")`. | The second item is the Eventstream name, stored in `_source`. |
| Overlap | `#L33` | 10 minutes. | Stated: `#L16`. |
| Paths | `#L36-L41` | `lakehouse_root()` builds the OneLake root from the lakehouse ID (looked up by name). `BRONZE` and `RUN_LOG` (`ops.run_log` in `lh_silver`). | |
| `last_watermark(table)` | `#L52-L56` | Finds the newest `watermark` of a succeeded run for `bronze.<table>`. Returns it as a datetime, or None. | Stored as ISO text, parsed back (inferred). |
| `log_run(...)` | `#L59-L62` | Appends one row to `ops.run_log` with the schema read from the table. | |
| `ingest(table, eventstream)` | `#L65-L105` | The whole load. See the sub-steps below. | |
| Sub-step: no landing yet | `#L70-L72` | If the landing table does not exist, log success with zero rows and return. | Lets the first run work before any event arrives (inferred). |
| Sub-step: read new rows | `#L73-L78` | Reads the watermark. If set, keeps rows where `EventEnqueuedUtcTime > watermark - 10 min`. Caches. Counts. | Stated: `#L16-L17`. The Eventstream enqueue time is the landing clock (inferred). |
| Sub-step: new watermark | `#L79` | Max enqueue time in this batch. | |
| Sub-step: type and map | `#L82-L87` | Sets `_ingested_at` from the enqueue time, `_source` from the flow name, `_batch_id` from the run ID. Converts `event_ts` to timestamp and `event_date` to date. Casts every column to the type in the target table. | Stated: `#L18-L19`. |
| Sub-step: bad rows | `#L88-L90` | A row is bad if any NOT NULL column (from the target schema) is NULL after the cast. An unparseable timestamp becomes NULL, so it is also bad. | Stated: `#L20`. |
| Sub-step: dedupe | `#L90` | Good rows are de-duplicated on `event_id` within the batch. | Across batches the MERGE does the job (see next). |
| Sub-step: quarantine | `#L92-L94` | Bad rows are appended to `_quarantine_<table>` with a `_reason` and `_run_id`. | |
| Sub-step: MERGE | `#L95-L98` | Counts the target, then `MERGE ... ON event_id AND event_date`, insert-only (`whenNotMatchedInsertAll`). | Stated: `#L21`. Event date is in the join so Delta can prune partitions (inferred). |
| Sub-step: counts | `#L99` | Inserted rows = count after minus count before. | |
| Sub-step: log success | `#L100` | Logs rows in, inserted, quarantined and the new watermark. | |
| Error path | `#L103-L105` | On any error logs `failed` with the first 2000 characters of the message, then re-raises. | |
| Main | `#L116-L117` | Runs the two flows in order and prints each result. | |

**Watch out** (see section 13): `#L99` (W8) counts the whole table twice per flow per run. `#L52-L56` (W22) compares watermark text.

### 4.2 `fabric/data/nb_ingest_ref.Notebook/notebook-content.py`

**Purpose:** loads three reference tables from parquet files into Bronze, as a full refresh (stated: `#L13-L19`).

**Inputs:** `lh_bronze/Files/landing/ref/<table>.parquet` for each of the three tables. These files are uploaded by `generator/onelake.py` (outside this part; see W13).
**Outputs:** `bronze.ref_geography_de`, `bronze.ref_category_translation`, `bronze.ref_holiday_de`; `_quarantine_<table>`; `ops.run_log` rows.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L19` | Full refresh, target schema from the contract, quarantine for NULLs, one run-log row, idempotent. | (stated) |
| Setup | `#L26-L38` | Run ID `ref-...`, env, `TABLES` list, OneLake roots. | |
| `log_run` | `#L49-L53` | Same as ingest. Writes `watermark` as None. | Ref loads have no watermark (inferred). |
| `load(table)` | `#L56-L81` | See sub-steps. | |
| Sub-step: target schema | `#L61` | Reads the target's schema from the Delta table. | Target schema comes from the contract by way of DDL (stated: `#L15-L16`). |
| Sub-step: read and stamp | `#L62-L65` | Reads the parquet file. Adds `_ingested_at` (Spark `current_timestamp`), `_source` (file path), `_batch_id` (run ID). | `_ingested_at` here is a load clock, not the enqueue clock used in 4.1 (W19). |
| Sub-step: cast | `#L66` | Selects exactly the target columns, cast to their types. | Nothing is added (stated: `#L16`). |
| Sub-step: bad rows | `#L67-L70` | Bad = NULL in any NOT NULL target column. If there are no NOT NULL columns the condition is `false`. | |
| Sub-step: quarantine | `#L71-L75` | Counts, then appends bad rows to `_quarantine_<table>` with the reason. | Appends on every run, so re-runs add duplicates (W7). |
| Sub-step: overwrite | `#L76` | Overwrites the target with good rows. `overwriteSchema` is false. | Full refresh (stated). A schema change makes the write fail on purpose (inferred). |
| Sub-step: log | `#L77` | Success with rows in, rows out and quarantined. | |
| Error path | `#L79-L81` | Logs failure and re-raises. | |
| Main | `#L92-L94` | Loads the three tables and prints each result. | |

---

## 5. `nb_silver_lib`: the shared library for Silver and Gold

**Purpose:** every Silver and Gold load uses this file through `%run nb_silver_lib`. It writes nothing on its own (stated: `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L14`).

The file has five parts:
1. Setup and secrets (`#L30-L97`).
2. Generic load engine for full-sync tables: `conform`, `sync`, `apply`, `load_table` (`#L108-L181`).
3. Incremental insert-only loads for events (`#L190-L271`).
4. Transforms that build each Silver table (`#L282-L382`).
5. Gold dimensions, facts, review enrichment and write-back (`#L391-L815`).

### 5.1 Setup, secrets and the run context

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| Imports | `#L23-L28` | `datetime`, `uuid`, `notebookutils`, `DeltaTable`, `F`. | |
| `MACRO_REGION` | `#L30-L36` | Maps each Bundesland code to its macro region (Nord, Ost, West, Sued). | "Same as generator/geography.py (tested)" (stated, `#L30`). Test: `tests/pipelines/test_silver_lib.py#L40-L41`. |
| `TECH_COLS` | `#L37` | `_updated_at` and `_run_id`. These never count as changes in the MERGE. | (inferred from `sync`) |
| `NONPROD_ENVS` | `#L38` | `feat` and `dev`. Environments where missing secrets are not fatal. | (inferred; see W6) |
| `SALT_SECRET` | `#L39` | Default name of the salt secret. | (inferred) |
| `Ctx` class | `#L42-L67` | Holds the run ID, the environment, the OneLake root of each lakehouse, and paths for tables (`bronze_table`, `silver_path`, `gold_path`, `path`, `table`). `path` maps a layer name to a path. | Keeps the lakehouse IDs in one place (stated, the class docstring `#L43`). |
| `var(name)` | `#L70-L75` | Reads a Variable Library value, or returns None if the variable does not exist. | Lets the code run before a variable is added (stated: `#L74`). |
| `secret(name)` | `#L78-L83` | Reads a Key Vault secret through `notebookutils.credentials.getSecret`. Fails if `key_vault_uri` is not set. | Secrets are read at run time as the running identity, never stored (stated: `#L79`). |
| `pseudo_salt(ctx)` | `#L86-L97` | Returns the salt for customer pseudonyms. In feat and dev, if the vault is not readable, it returns a fixed placeholder string and prints a warning. In test and prod it raises. | Stated: `#L87-L89`. The placeholder is in Git (W6). |

### 5.2 The full-sync engine: `table_constraints`, `conform`, `sync`, `apply`, `log_run`, `load_table`

| Function | Lines | What it does | Why (label) |
|---|---|---|---|
| `table_constraints(path)` | `#L108-L111` | Reads the Delta CHECK constraints of a table from its table properties, returns `{name: expression}`. | So the rule is applied in code exactly as the table enforces it (inferred). |
| `conform(df, schema, constraints, checks, keep)` | `#L114-L126` | Casts to the target schema. Builds a `_reason` per row from: NULL in a NOT NULL column (`#L122`), each Delta CHECK expression (`#L123`), and each extra check such as an FK flag (`#L124`). Returns `(good, bad)`. `bad` carries `_reason`. | Stated: `#L15-L17`. |
| `sync(good, path, key, protect)` | `#L129-L147` | One MERGE on the business key. Updates a row only if a compared column changed, using a null-safe compare (`#L133-L134`). Inserts new keys (`#L140`). Deletes target keys that are not in the source, except rows matching `protect` (`#L141`). Returns inserted, updated and deleted counts from the Delta history (`#L143-L147`). | Stated: `#L18-L20`. The "no commit when nothing changed" rule is stated at `#L144`. |
| `apply(src, checks, target, quarantine, key, run_id, protect)` | `#L150-L161` | Adds `_updated_at` (Spark time) and `_run_id` (`#L153`). Conform (`#L154`). Caches good rows (`#L155`). Counts source and bad rows (`#L156`). Appends bad rows to the quarantine table with schema merge (`#L157-L158`). Runs `sync` on the good rows (`#L159`). | Stated: `#L151`. |
| `log_run(ctx, table, ...)` | `#L164-L168` | Appends one `ops.run_log` row. | |
| `load_table(ctx, table, build, key, layer, protect)` | `#L171-L181` | Calls `build()` to get `(df, checks)`, then `apply`, then logs success. On error logs failure and re-raises. | |

**Watch out for this block:** W1 (sync deletes rows that were quarantined) and W2 (quarantine grows every run). Both are in section 13.

### 5.3 The incremental insert-only engine (events)

Why it is a separate engine (stated, `#L192-L201`): events never change. Insert-only is cheaper than a compare, and deferral handles events whose order or product has not arrived yet.

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| `OVERLAP`, `DEFER_FOR`, `TS_COL` | `#L202-L204` | 10 minutes overlap, 24 hours defer limit, the landing time column name `_landed_at`. | Stated in `#L193-L201`. |
| `landed_after(df, wm)` | `#L207-L210` | Adds `_landed_at` from `_metadata.file_modification_time` (the data file's time). Keeps rows that landed after `watermark - 10 min`. | Stated: `#L193-L197`. Why not `_ingested_at`: events held by a paused destination arrive hours late with old enqueue times (stated, `#L194-L196`). |
| `last_watermark(run_log_path, table)` | `#L213-L218` | Watermark of the most recent succeeded run (by end time, not the max). | Stated: `#L214`. The max would skip deferred events (inferred from the deferral design). |
| `_insert_new(df, path, merge_on)` | `#L221-L231` | Creates the table if missing. Otherwise MERGE with insert-only. Returns the number inserted. | Insert-only: an already-seen key is left alone (inferred from the name and code). |
| `incremental_apply(...)` | `#L234-L253` | Conform, then split bad rows into deferred and quarantined. A row is deferred only if every failed check is an FK check (`#L241`) and it landed less than 24 h ago (`#L242`). Quarantined rows go to the quarantine table with insert-only (`#L247-L248`). Good rows are inserted (`#L249`). Returns the new watermark: the earliest deferred time if any, else the latest landed time (`#L252-L253`). | Stated: `#L199-L201`. |
| `load_incremental(ctx, table, source, build, key, merge_on)` | `#L256-L271` | Reads the watermark, reads the Bronze rows that landed after it, runs `build`, then `incremental_apply`. Logs the new watermark as text. | |

Note on the watermark: a deferred row moves the watermark back to its landing time, so the next run reads it again (stated `#L199-L200`). The selftest checks this (section 8).

### 5.4 Transforms that build each Silver table

Each `build_*` returns `(DataFrame, checks)`. The DataFrame is Silver-shaped. `checks` are boolean columns that become extra quarantine reasons (stated: `#L282`).

| Function | Lines | Logic | Why (label) |
|---|---|---|---|
| `MOVEMENT_SIGN` | `#L284-L286` | Sign per WMS event type: GOODS_RECEIPT +1, RETURN_RECEIPT +1, PICK -1, STOCK_ADJUST -1, PACK 0, SHIP 0. Unknown types give a NULL sign, so the row is quarantined. | Stated: `#L284-L285`. Test: `tests/pipelines/test_silver_lib.py#L101-L106`. |
| `fk(df, checks, name, col, ref, ref_col)` | `#L289-L294` | Left-joins the distinct keys of the reference table and adds check `fk_<name>` (true when a match exists). | Distinct keys so the join cannot multiply rows (inferred). |
| `_known_postal` | `#L297-L299` | FK check of `postal_code` to geography. | |
| `build_geography` | `#L302-L304` | Adds `macro_region` from the map. | |
| `build_holiday` | `#L307-L308` | Passes through. | |
| `build_customer(shop_customer, geography, salt)` | `#L311-L317` | `customer_pseudo_id = sha2(customer_unique_id + salt, 256)`. Passes `customer_id`, `postal_code`, `city`, `region_code`. Renames `created_at` to `first_seen_at`. Checks the postal code. | Stated: `#L7-L8` of nb_silver_master. Only `customer_unique_id` is hashed; the test checks it (`tests/pipelines/test_silver_lib.py#L109-L113`). |
| `build_product(shop_material, ref_category_translation)` | `#L320-L327` | Left-joins the English and German category. Missing category becomes `unknown`. `volume_cm3 = length x height x width`. Renames `material_id` to `product_id`. | Stated: nb_silver_master `#L28-L29`. |
| `build_seller` | `#L330-L332` | Renames `vendor_id` to `seller_id`. FK check on postal code. | |
| `build_sales_order(header, customer, warehouse)` | `#L335-L341` | Selects the header fields. FK checks to customer and warehouse. | |
| `build_order_line(item, sales_order, product, seller)` | `#L344-L356` | `net = net_price` as decimal(12,2). `vat = round(net x vat_rate, 2)`. `gross = net + vat`, so the contract check holds exactly. Renames `material_id` to `product_id` and `vendor_id` to `seller_id`. FK checks to order, product and seller. | Stated: `#L345`. |
| `build_payment(payment, sales_order)` | `#L359-L362` | Selects fields. FK to order. | |
| `build_wms_movement(wms_event, product, warehouse)` | `#L365-L373` | Adds `quantity_signed = quantity x sign`. Renames `material_id` to `product_id`. Keeps `_landed_at`. FK checks to product and warehouse. | Stated: `#L7`. |
| `build_shipment_event(carrier_event, sales_order, carrier)` | `#L376-L382` | Selects fields. FK checks to order and carrier. | |

### 5.5 Gold dimensions

Section header stated: `#L393-L400`. Surrogate keys are `xxhash64(business key)`. SCD2 keys hash the business key and `valid_from`. The `-1` unknown member is never touched (stated).

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| `UNKNOWN_FROM`, `OPEN_END` | `#L402-L403` | 1900-01-01 and 9999-12-31. | Stated `#L400`: 1900-01-01 is the first version's start so every fact finds a row. |
| `row_hash(cols)` | `#L406-L407` | SHA-256 over the tracked columns joined by `||`, NULL becomes `<null>`. | Change detection for SCD2 (inferred). Delimiter collisions are possible in principle (inferred). |
| `with_geography_key(df, dim_geography)` | `#L410-L414` | Left-joins postal code to geography key. Missing means `-1`. | Stated: nb_gold_load_dims `#L8-L9`. |
| `scd2_apply(src, target, bk, sk, tracked, run_id, now)` | `#L417-L453` | Builds the new versions and the staged MERGE. Details below. | Stated `#L397-L401`. |
| `load_scd2` | `#L456-L465` | Calls `scd2_apply`, logs inserted plus changed as rows out. Deleted keys are not logged in rows out. | |
| `build_dim_geography` | `#L468-L471` | Key `xxhash64(postal_code)`. Keeps region, macro region, lat and lon. | |
| `build_dim_seller` | `#L474-L476` | Key `xxhash64(seller_id)`, geography key via postal code. | |
| `build_dim_warehouse` | `#L479-L482` | Key `xxhash64(warehouse_code)`, geography key. | |
| `build_dim_carrier` | `#L485-L486` | Key `xxhash64(carrier_code)`. | |
| `DIM_CUSTOMER_TRACKED` | `#L489` | `geography_key, region_code, first_order_date`. | Changes here make a new version. |
| `DIM_PRODUCT_TRACKED` | `#L490` | `category_en, category_de, weight_g, volume_cm3, vat_rate`. | |
| `build_dim_customer(customer, dim_geography)` | `#L493-L504` | One row per person: the latest record (by `first_seen_at` then `customer_id`, `#L498-L499`) gives location. `first_order_date` is the earliest `first_seen_at` (`#L500-L503`). `_change_ts` is the latest `first_seen_at`. Adds geography key. | Stated `#L494-L495`. See W11 about what `first_seen_at` means. |
| `build_dim_product(product)` | `#L507-L509` | Passes through the tracked fields. `_change_ts` is null, so changes start at the run time. | Stated: `#L400-L401`. |

**The SCD2 engine in detail** (`scd2_apply`, `#L417-L453`):

1. `src` is one row per key with `row_hash` over the tracked columns (`#L423`).
2. `cur` is the current row per key in the target, excluding the unknown member (`#L424-L425`).
3. Left join source to current (`#L426`).
4. New keys: no current row (`#L427`). Valid from 1900-01-01.
5. Changed keys: current row exists and hash differs (`#L429-L431`). Valid from `_change_ts` if it is later than the current row's start, else `later = max(run time, current start + 1 s)` (`#L428`, `#L430`). This keeps versions in order.
6. Surrogate key `xxhash64(bk, valid_from)`, valid to 9999-12-31, current = true (`#L433-L435`).
7. Staged MERGE (`#L439-L445`): each changed key appears twice. One copy has a NULL merge key, so it never matches and gets inserted as the new version. The other copy has the business key, so it matches the open current row. That row gets `valid_to = new valid_from` and `is_current = false`.
8. Deleted keys (`#L446-L449`): keys in the target that are missing from the source lose all their versions (except the unknown member).

Why staged (stated: `#L397-L399`): one MERGE does both the close and the insert.
Why the second copy has the business key (inferred from `#L441-L445`).

### 5.6 Gold facts

Header stated: `#L521-L523`. Facts are full recomputes, then a compare-MERGE, so only changed rows are written (stated `#L521-L522`). Date keys are `yyyymmdd` and time keys are `hour*100+minute`, with -1 for a moment that did not happen (stated, `#L523`).

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| `HANDED_OVER` | `#L525` | Statuses that mean a parcel has left the warehouse: PICKED_UP, IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERED, DELIVERY_FAILED, RETURNED. | (inferred from name and use in `build_fact_delivery`) |
| `date_key(c)` | `#L528-L529` | NULL becomes -1, else `yyyyMMdd` as int. | Stated `#L523`. Uses the Spark session time zone (W30). |
| `time_key(c)` | `#L532-L533` | NULL becomes -1, else hour x 100 + minute. | Stated `#L523`. |
| `lookup_key(df, dim, df_col, dim_col, sk, out)` | `#L536-L539` | Left-joins a dim to get its surrogate key. No match gives -1. | Stated `#L524`: failed lookups give -1. |
| `scd2_key(df, dim, df_col, dim_col, sk, at_col, out)` | `#L542-L548` | Range join: key of the SCD2 version where `valid_from <= at < valid_to`. No match gives -1. | Stated `#L543`. Overlapping versions would duplicate fact rows (W21). |
| `order_base(sales_order, customer, dim_customer, dim_warehouse, dim_geography)` | `#L551-L557` | One row per order. Adds the customer key as it was at purchase, the warehouse key, and the ship-to geography key (customer postal code). | Stated `#L552`. |
| `build_fact_order_line(order_line, base, dim_product, dim_seller)` | `#L560-L568` | Joins the order base. Product key as at purchase time. Seller key. Adds `order_line_key = xxhash64(order_id, item_no)`, order date and time keys, `quantity = 1`, and the money columns. | Stated `#L524`. |
| `build_fact_payment(payment, base)` | `#L571-L575` | Key `xxhash64(order_id, payment_seq)`, order date key, customer key, payment fields. | |
| `build_fact_delivery(base, order_line, wms_movement, shipment_event, dim_carrier)` | `#L578-L625` | Accumulating snapshot per order. Details below. | Stated `#L579` and `#L8-L9` of nb_gold_load_facts. |
| `build_fact_return(wms_movement, order_line, base, dim_product, dim_warehouse)` | `#L628-L638` | RETURN_RECEIPT rows joined to the order line for product and refund. `refund_amount = gross of the order line`. | Stated `#L10` of nb_gold_load_facts. |
| `build_fact_stock_snapshot(wms_movement, dim_product, dim_warehouse)` | `#L641-L660` | Daily per warehouse and product. Details below. | Stated `#L642-L644`. |
| `build_fact_review(review, base)` | `#L794-L801` | Review with customer and warehouse keys (default -1). No free text. | Stated, `#L12` of nb_gold_load_facts. |

**`build_fact_delivery` in detail:**
- WMS events are grouped per order (`#L581-L585`): first PICK (`_first_pick`), last PICK (`picked_ts`), last PACK, last SHIP, number of distinct items shipped, last RETURN_RECEIPT.
- Carrier events are grouped per order (`#L588-L591`): carrier of the latest handed-over status (`max_by`), delivered time, failed time, returned time, last carrier event time.
- Order lines are counted per order (`#L592`).
- Joined to the base (`#L593`).
- `shipped_ts` = WMS SHIP time, or the SQL handover time if WMS has none (`#L594`). `delivered_ts` = SQL time, or the carrier DELIVERED time (`#L595`). Item counts default to 0 (`#L596-L597`). Stated: "fills in as events arrive" (`#L579`).
- Carrier key only if shipped (`#L598`), then looked up (`#L599`). Otherwise -1, matching the contract (stated: contract `fact_delivery.yml`, carrier_key description).
- Status, first match wins: canceled or unavailable order, then returned, then failed, then delivered, shipped, packed, picked, open (`#L600-L605`). Inferred: the order matters because a canceled order is never delivered.
- On time: delivered before the end of the promised date (`#L607-L608`). Stated in the contract.
- In full: known only when shipped and at least one item shipped, then items shipped equals items ordered (`#L609-L611`). Stated in the comment at `#L609`.
- OTIF: on time and in full (`#L625`). With NULL logic it is NULL while either side is unknown.
- Pick-to-ship hours: first pick to shipped (`#L622-L623`). Delivery days: purchase to delivered, in days (`#L624`).

**`build_fact_stock_snapshot` in detail** (`#L641-L660`):
- Per warehouse, product and day: receipts (GOODS_RECEIPT), issues (PICK and STOCK_ADJUST, as positive numbers), returns (RETURN_RECEIPT), and the net (`#L647-L652`).
- `on_hand_qty` is the running sum of the net over all earlier days for that pair (`#L653-L654`). A report takes the last row on or before a date (stated `#L642-L643`).
- Product is looked up as at the end of the day (`_eod`, `#L655-L656`). Warehouse by code (`#L657`).
- Rows with an unknown product or warehouse are quarantined, not given -1, because -1 would collide in the primary key (stated: `#L643-L644`).

### 5.7 Review enrichment (Nebius LLM)

Header stated: `#L669-L676`. Only non-empty text goes to the LLM. Cache by text hash and model. At most `MAX_NEW` new texts per run. Failed calls are retried next run. The answer is validated.

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| `REVIEW_TOPICS`, `SENTIMENTS` | `#L677-L678` | Allowed topics and labels. Tested against the contract (`tests/pipelines/test_silver_lib.py#L169-L172`). | |
| `LLM_SYSTEM` | `#L679-L686` | Prompt: return JSON with language, English translation, sentiment label and score, topic. | |
| `LLM_CACHE_SCHEMA` | `#L687-L688` | Schema of the cache table `silver._llm_cache`. | |
| `clean_llm_result(raw)` | `#L691-L708` | Checks the answer is an object. Clamps the score to -1 to 1. If the label is missing or unknown, derives it from the score (positive above 0.25, negative below -0.25, else neutral). Unknown topic becomes `other`. Language is the first two letters. | Stated: `#L675-L676`. The 0.25 thresholds are (inferred). |
| `nebius_caller(base_url, api_key, model, timeout, retries)` | `#L711-L739` | Returns a function that calls the OpenAI-compatible chat endpoint with JSON mode, temperature 0, 500 max tokens and text cut at 4000 characters (`#L722-L723`). Retries on network errors, 408, 429 and 5xx with 2 s, 4 s, 8 s backoff (`#L735-L736`). Other 4xx fail at once (`#L733-L734`). Parses the first `{` to last `}` of the reply (`#L731-L732`). | Stated: `#L712`. The key is never printed (stated in nb_silver_review `#L27`). |
| `enrich_reviews(bronze_review, cache_path, call, model, max_new, workers)` | `#L742-L786` | See sub-steps. | Stated: `#L743`. |
| Sub-step: text and hash | `#L746-L751` | Text = title and message joined by a newline, trimmed. Hash = SHA-256 of the text, null when there is no text. | Trim uses a regex, not `F.trim`, because `F.trim` removes spaces only and not newlines (stated, `#L746`). |
| Sub-step: cache read | `#L752-L754` | Reads the cache table (empty if missing) and keeps rows for this model. | Keyed by model: a model change re-enriches (inferred from the filter). |
| Sub-step: to do | `#L755-L757` | Distinct texts without a cached answer for this model. Counts them. | |
| Sub-step: call | `#L758-L775` | `call` is None when no LLM is configured, so nothing is called (`#L758`). Otherwise takes up to `max_new` texts and calls them with 8 threads (`#L768-L769`). Each answer is validated. Failures are counted and the first error text is kept (`#L770-L772`). | Stated: `fabric/data/nb_silver_review.Notebook/notebook-content.py#L28-L29` (cache, limit) and `#L40` (no key means rows load unenriched). |
| Sub-step: write cache | `#L776-L778` | Appends new answers to the cache. | |
| Sub-step: join back | `#L779-L783` | Joins answers to reviews on the hash. Reviews with no answer keep NULL enrichment. | Stated: `#L673`. |
| Sub-step: stats | `#L784-L786` | Returns stats: texts needing LLM, called, enriched now, failed, still pending, first error. | |
| `build_review(enriched, sales_order)` | `#L789-L791` | FK check to sales order. | |

Why comments can hold PII (stated): `fabric/data/nb_silver_review.Notebook/notebook-content.py#L30`. Silver keeps it, Gold does not (`#L794-L801`).

### 5.8 Write-back to Gold

| Item | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L804-L805` | Current write-back rows from Bronze to Gold, without `changed_by`. `changed_at` is `valid_from` of the current row. Rows whose `valid_to` is not the open end are history, not current. | Stated. |
| `WB_COLUMNS` | `#L806-L810` | Columns per table, without `changed_by`, `valid_from` and `valid_to`. | Stated `#L804`. Test: `tests/pipelines/test_writeback_udf.py#L168-L174`. |
| `build_wb(table, bronze)` | `#L813-L815` | Keeps rows with `valid_to >= 9999-01-01`. Selects `WB_COLUMNS` and renames `valid_from` to `changed_at`. | Stated `#L805`. The mirror holds current rows, so the filter is a guard (inferred). |

Load: `nb_gold_load_wb` runs `load_table` (overwrite style, MERGE with deletes), so a row removed in Bronze disappears in Gold (section 6.3).

---

## 6. Orchestration and load notebooks

Every notebook below starts with `%run nb_silver_lib` (or the file has a comment saying that is not needed). Fabric needs this exact line in the first cell (`tests/pipelines/test_silver_lib.py#L51-L58`). Each notebook builds a `Ctx` and calls `load_table` or `load_incremental`.

### 6.1 Silver loads

**`fabric/data/nb_silver_ref.Notebook/notebook-content.py`** (`#L24-L36`)
- Purpose: geography and holidays from Bronze to Silver (stated `#L25`).
- Contract says overwrite; code does a full-sync MERGE. Reason (stated `#L26-L27`): unchanged input makes zero changed rows, so Gold's Change Data Feed stays quiet.
- Warehouse and carrier are seeded by DDL, nothing to load (stated `#L28`).
- Calls: `load_table` for `geography` (`#L32`, key `postal_code`) and `holiday` (`#L33`, key `holiday_date, scope`).

**`fabric/data/nb_silver_master.Notebook/notebook-content.py`** (`#L24-L43`)
- Purpose: customers, products and sellers (`#L25-L30`).
- `salt = pseudo_salt(ctx)` (`#L34`). The salt is read at run time and never stored (stated `#L27`).
- Geography is read once and used for the FK checks (`#L35`).
- `load_table` for `customer` (`#L37`), `product` (`#L38-L39`), `seller` (`#L40`).
- Deletion: keys removed in the SQL DB are removed here too (stated: `#L32`, "GDPR deletion flow step 2"). The sync does this by design, see W1.

**`fabric/data/nb_silver_orders.Notebook/notebook-content.py`** (`#L24-L43`)
- Purpose: orders, order lines and payments (`#L25-L26`).
- Full compare every run, not a watermark. Reason (stated `#L27-L29`): `changed_at` is business time. For items it is the shipping limit, days ahead, so a watermark on it would skip rows. The MERGE writes only rows that changed, so Gold's CDF stays incremental.
- Calls: `sales_order` (`#L35-L36`), `order_line` (`#L37-L38`), `payment` (`#L39-L40`).

**`fabric/data/nb_silver_events.Notebook/notebook-content.py`** (`#L24-L43`)
- Purpose: WMS movements and carrier shipment events (`#L25-L27`).
- Incremental and insert-only (`#L25`). Reads from the last watermark minus 10 minutes (`#L28-L29`).
- Deferral and 24 h quarantine (`#L30`).
- Must run after `nb_silver_orders` (`#L31`).
- Calls: `load_incremental` for `wms_movement` (`#L35-L37`) and `shipment_event` (`#L38-L40`).

**`fabric/data/nb_silver_review.Notebook/notebook-content.py`** (`#L24-L47`)
- Purpose: reviews with LLM enrichment (`#L25`).
- `MAX_NEW = 300` (`#L32`): a cost and time bound per run (stated: `fabric/data/nb_silver_review.Notebook/notebook-content.py#L29`, "At most MAX_NEW new texts per run").
- Calls `nebius_caller` with the base URL from Variable Library and key and model from Key Vault (`#L35-L36`). If that fails: raises in test and prod, and continues with no enrichment in feat and dev (`#L37-L41`, stated `#L29`).
- Runs `enrich_reviews` (`#L42`). Logs the LLM stats as a separate run-log row (`#L43-L44`). First error is kept for diagnosis; it never contains the key (stated `#L44`).
- Loads `review` with `build_review` (`#L45`). FK to sales order.

### 6.2 `fabric/data/nb_silver_microbatch.Notebook/notebook-content.py`

**Purpose:** the 15-minute micro-batch that runs ingest, Silver and Gold in one Spark session (stated: `#L14-L15`, F2 reason: "a pipeline with one notebook activity per step would start a session per step and take longer than the interval").

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L20` | Order, skip rule, schedule off by default. | (stated) |
| `INGEST`, `STEPS` | `#L29-L31` | Ingest is one step. Then 8 steps in order: ref, master, orders, events, review, dims, facts, wb. | Stated `#L16`. Matches `test_microbatch.py#L19-L23`. |
| `BRONZE_TABLES` | `#L32-L34` | 15 Bronze tables whose Delta versions decide whether Silver and Gold run. Includes the 3 write-back tables. | Write-back must trigger a batch (stated: `tests/pipelines/test_microbatch.py#L26-L28`). |
| Run ID, env, roots | `#L37-L41` | Run ID `mb-...`. Environment. OneLake roots for Bronze and the run log. | |
| `dag(names)` | `#L44-L49` | Builds a linear DAG for `runMultiple`, one activity per step, each depending on the previous one, concurrency 1. | Stated `#L16`. Timeout 1800 s per cell (`#L35`). |
| `bronze_versions()` | `#L52-L57` | Delta version of each Bronze table (`history(1)`). None if the table does not exist. | Change detection. Untested on shortcuts (W10). |
| `last_versions()` | `#L60-L64` | Reads the versions stored by the last succeeded batch, from `ops.run_log` rows whose target is `ops.microbatch`. | Stated `#L17-L18`. |
| `log(...)` | `#L67-L70` | Writes one `ops.run_log` row for this batch, with the versions as JSON in the watermark column. The step count goes into the `rows_out` column. | Stated `#L17-L18`. The step count in `rows_out` is (inferred) misuse of that column (W9). |
| Main | `#L81-L94` | Runs ingest. Reads versions. If they equal the last batch's versions, logs success and skips Silver and Gold (`#L85-L87`). Otherwise runs the steps (`#L89`), logs success, and prints the names (`#L90-L91`). On error logs failure and re-raises. | Stated `#L17`. |

Schedule: off by default because Fabric keeps schedules outside Git (stated `#L19-L20`). `tests/pipelines/test_microbatch.py#L46-L53` tests the schedule payload.

### 6.3 Gold loads

**`fabric/data/nb_gold_load_dims.Notebook/notebook-content.py`** (`#L24-L46`)
- Purpose: Silver to Gold dimensions (`#L25-L26`).
- Order (stated `#L27-L28`): geography first, then seller, warehouse, carrier (SCD1). Customer and product are SCD2.
- `scd1` helper (`#L35`): `load_table` with `layer="gold"` and `protect` set to "the -1 row is never deleted".
- Calls (`#L36-L44`): four SCD1 dims and two SCD2 dims (`load_scd2`).
- Dates and time are not here; they are seeded by DDL (stated `#L26`).

**`fabric/data/nb_gold_load_facts.Notebook/notebook-content.py`** (`#L24-L55`)
- Purpose: Silver and Gold dims to Gold facts (`#L25-L26`).
- `base = order_base(...).cache()` (`#L37-L38`). Built once, shared by every fact, then unpersisted at the end (`#L53`).
- `fact` helper (`#L39`): `load_table` with `layer="gold"`.
- Facts (`#L40-L51`): order line, payment, delivery, return, stock snapshot, review. Each has its business key as the MERGE key.
- The stock snapshot key includes the surrogate keys (`#L49-L50`), because its PK is the date, warehouse and product.
- Runs after the dims (`#L33`).

**`fabric/data/nb_gold_load_wb.Notebook/notebook-content.py`** (`#L24-L40`)
- Purpose: write-back rows from Bronze to Gold (`#L25-L26`).
- Overwrite of current state (`#L27-L29`): new rows inserted, changed rows updated, rows gone from the source deleted. Re-running with unchanged input changes nothing.
- Bad rows go to `gold._quarantine_wb_<table>` (`#L30`).
- `load` helper (`#L33`), then three calls (`#L34-L37`), each with its business key.
- Order does not matter (`#L31`, stated).

### 6.4 `fabric/data/nb_ops_smoke.Notebook/notebook-content.py`

**Purpose:** CI smoke test. Reads the active Variable Library value set and prints one line (`#L13-L14`, stated). It shows the deploy works and the environment is right (`#L14`).

| Line | What it does |
|---|---|
| `#L15` | Imports `notebookutils`. |
| `#L17` | Reads `env_name` from `vl_shoppulse`. |
| `#L18` | Prints the env and the Spark version. |

Owner is the DE Manager (stated `#L13`).

---

## 7. `nb_ddl_*`: generated table notebooks

The four notebooks `nb_ddl_10_sqldb`, `nb_ddl_20_bronze`, `nb_ddl_30_silver` and `nb_ddl_40_gold` are generated. Section 2.3 explains the generator block by block, and the table in that section says what each notebook creates. Do not edit them by hand. Change the contract or `sql/` and re-run the generator.

Facts about the generated files (inferred from the code, not verified by running):
- Each file has a `# GENERATED ... DO NOT EDIT BY HAND` line near its top (for example `fabric/data/nb_ddl_10_sqldb.Notebook/notebook-content.py#L13`).
- The contract details are written in as JSON (`fabric/data/nb_ddl_40_gold.Notebook/notebook-content.py#L201`, the start of `SPECS`).
- Each notebook has a `.platform` file with the stable `logicalId` (generator `#L401-L406`).

---

## 8. `nb_silver_selftest`: Spark unit tests inside Fabric

**Purpose:** runs the Silver library's behaviour on a real Spark engine, because the laptop has no Java or Spark (stated: `fabric/data/nb_silver_selftest.Notebook/notebook-content.py#L25`). It writes only to scratch tables under `lh_silver` `Files/_selftest/<run_id>` and removes them at the end (stated `#L26-L27`, `#L461-L462`).

| Block | Lines | What it does |
|---|---|---|
| Setup | `#L34-L38` | Context, scratch path, a fixed salt `selftest-salt`, a fixed date. |
| `scratch_table(name, layer)` | `#L41-L48` | Copies a real table's schema (and CHECK constraints) into scratch. For Gold it keeps the `-1` row. |
| `run(name, src, key)` | `#L51-L59` | A scratch version of `apply`. Returns inserted, updated, deleted and quarantined. |
| `expect` and `read` | `#L62-L69` | Assert helper that records each passed check. |
| `test_geography` | `#L80-L95` | Bad PLZ and unknown region are quarantined. Re-run is a no-op. Macro region is right. |
| `test_customer` | `#L98-L124` | Pseudonym equals `sha256(unique_id + salt)` (`#L115-L116`). `customer_unique_id` never becomes a column (`#L117`). A moved customer makes an update, and a removed one is deleted (GDPR, `#L120-L123`). |
| `test_product` | `#L127-L142` | Category fallback and volume. VAT 0.10 is quarantined. |
| `test_seller` | `#L145-L155` | Bad postal code is quarantined. |
| `test_orders` | `#L180-L213` | Later milestone updates the order (`#L193`). Net, VAT and gross amounts (`#L205-L207`). Negative amount and unknown order are quarantined (`#L208-L209`). |
| `inc` and `test_events` | `#L216-L247` | Duplicate event is inserted once. Unknown event type is quarantined. An event with an unknown product is deferred, and the watermark stays at it (`#L239`). After 24 h it is quarantined. Quarantine is not duplicated on re-run (`#L244`). |
| `test_landed_after` | `#L250-L262` | A late event (old enqueue time) that lands now is read (`#L258`). The watermark uses landing time (`#L259-L260`). |
| `gold_run` | `#L265-L271` | Like `run`, with the `-1` protection. |
| `test_gold_scd1` | `#L277-L288` | Insert, no-op, change and delete. Unknown member kept. Surrogate key is `xxhash64(postal_code)` (`#L287-L288`). |
| `test_gold_scd2` | `#L294-L326` | First version from 1900-01-01. Moving creates one new version and closes the old one at the change time (`#L311-L312`). In-place correction uses the business time or the run time (`#L317-L322`). Deleted person loses all versions (`#L325`). |
| `test_gold_facts` | `#L329-L385` | SCD2 key at purchase time (`#L338`). Date and time keys (`#L339-L340`). Delivery status per milestone (`#L357-L358`). Carrier -1 until handover (`#L359`). OTIF for a delivered order (`#L361-L362`). Pick-to-ship hours (`#L363`). Unknown in-full when no SHIP events (`#L369-L370`). Stock snapshot carry-over (`#L382-L383`). Unknown product quarantined (`#L384-L385`). |
| `test_review_enrichment` | `#L388-L427` | One call per distinct text (`#L408-L409`). Shared text gets one enrichment (`#L411-L412`). Empty review: no call (`#L413`). Failed call loads unenriched (`#L414`). Answer validation (`#L416-L417`). Second run retries only the failed text (`#L420`). No LLM configured: nothing called (`#L421-L422`). Fact review keys (`#L426`). No free text (`#L427`). |
| `test_last_watermark` | `#L430-L439` | The watermark is the latest succeeded run, not the largest value (`#L438`). |
| Run | `#L450-L464` | Runs the 12 tests in order. On failure, logs the failure to `ops.run_log` (`#L459`) and re-raises. Always removes the scratch folder (`#L461-L462`). On success logs and prints each check. |

Started by `tests/pipelines/test_silver_fabric.py` (stated: `#L28`, selftest header).

Watch out: the header says the notebook never writes to `ops.run_log` (`#L26-L27`), but `#L459` and `#L463` do write `selftest` rows there. See W3.

---

## 9. `udf_writeback`: the User Data Function for the Fabric App

### 9.1 `fabric/data/udf_writeback.UserDataFunction/function_app.py`

**Purpose:** three functions, one per write-back table. Each one only runs the DE2 procedure for its table. No inline SQL, no reads (stated: `#L3-L4`).

**Input:** arguments from the app. The signed-in user's UPN comes from the call context, never from a parameter (stated `#L5-L8`).
**Output:** `{"saved": bool, "message": str}`, the shape the app adapter expects (stated `#L8`).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Docstring | `#L1-L9` | Owner, issue, purpose, connection, user rule. | (stated) |
| Imports and constants | `#L10-L16` | `fabric.functions`, logger, the connection alias `sqldbshop`. | The alias is the name of the data connection in `definition.json` (`#L16`, stated). |
| `RULES` | `#L18-L24` | Maps each CHECK constraint name to a plain message for the user. | Stated `#L17`. Turns SQL errors into readable messages. |
| `_user(ctx)` | `#L27-L32` | Reads `PreferredUsername` (the UPN) from the call context. Raises `UserThrownError` if missing, so nothing is written. | Stated `#L28-L31`. |
| `_reason(error)` | `#L35-L43` | Takes the last argument of the error, drops the ODBC prefix (text after the last `]`), cuts at ". (" and maps known constraint names to the RULES message. Falls back to the text. | Stated `#L36`. |
| `_save(connection, procedure, params, ctx)` | `#L46-L67` | Builds `EXEC <proc> @p1 = ?, ..., @changed_by = ?` from the parameter names (`#L49`). Passes the values as parameters, not in the string (`#L54`). Commits (`#L55`). On error: logs the exception type only, rolls back, returns `saved: false` with a message (`#L58-L64`). Always closes the connection (`#L65-L66`). Returns saved true on success (`#L67`). | Stated: parameters are used so values are never in the SQL text (inferred, standard practice). Logs only the type to avoid leaking data (inferred). See W17 for the connect call. |
| `delivery_flag(...)` | `#L72-L78` | Calls `_save` for `wb.usp_set_delivery_flag`. Empty comment becomes NULL (`#L78`). | Stated `#L70-L71`: Fabric rejects underscores in UDF parameter names, so the names are camelCase. |
| `forecast_override(...)` | `#L81-L88` | Calls `_save` for `wb.usp_set_forecast_override`. | Same. |
| `reorder_policy(...)` | `#L91-L99` | Calls `_save` for `wb.usp_set_reorder_policy`. Empty note becomes NULL (`#L99`). | Same. |

Decorators on each function (`#L72-L74`, `#L81-L83`, `#L91-L93`): `connection` binds the SQL data connection, `context` gives the call context, and `function` exposes the function.

### 9.2 `fabric/data/udf_writeback.UserDataFunction/definition.json`

| Block | Lines | What it does |
|---|---|---|
| Runtime | `#L3` | Python. |
| `connectedDataSources` | `#L4-L11` | One SQL database connection with alias `sqldbshop`, type `SqlDbNative`, pointing to the `sqldb_shop` item by its ID. The ID is not copied here. |
| `functions` | `#L12-L16` | Three functions, each `isPublicEndpointEnabled: true`. |
| `libraries` | `#L17-L22` | Pins `fabric-user-data-functions` version 1.0 from PyPI. |

Watch: public endpoint is on (W17).

### 9.3 `fabric/data/udf_writeback.UserDataFunction/resources/functions.json`

For each of the three functions (`#L5-L59`):
- An HTTP trigger: POST only, empty route, `authLevel: Anonymous` (`#L8`, `#L25`, `#L44`).
- A FabricItem input binding `sqldbshop` (`#L9`).
- The Fabric parameter list and return type `dict` (`#L11-L18`, `#L28-L38`, `#L47-L58`). These names must match the function signatures, and the test checks it (`tests/pipelines/test_writeback_udf.py#L136-L148`).

Why anonymous (inferred): the security is at the Fabric layer. The function refuses calls with no user (`function_app.py#L27-L32`). Verify this is the only protection (W17).

### 9.4 Which procedures it calls

| Function | Procedure | Parameters (in order) |
|---|---|---|
| `delivery_flag` | `wb.usp_set_delivery_flag` | `order_id, flag_type, comment, changed_by` |
| `forecast_override` | `wb.usp_set_forecast_override` | `category_code, warehouse_code, week_start, override_qty, reason, changed_by` |
| `reorder_policy` | `wb.usp_set_reorder_policy` | `warehouse_code, material_id, reorder_point, safety_stock, max_stock, note, changed_by` |

Tested against the SQL file (`tests/contracts/test_writeback.py#L22-L26`, `#L34-L38`).

---

## 10. `vl_shoppulse`: Variable Library

The Variable Library holds per-environment values. Notebooks read them with `notebookutils.variableLibrary.get("$(/**/vl_shoppulse/<name>)")`.

### 10.1 Variables (`fabric/data/vl_shoppulse.VariableLibrary/variables.json`)

| Name | Type | Default | Used by | Lines |
|---|---|---|---|---|
| `env_name` | String | `feat` | Every notebook that writes run logs (`env` column). Also `nb_ops_smoke`. | `#L4-L9` |
| `sample_fraction` | Number | `0.05` | Share of Olist orders the replayer uses (stated in its note, `#L14`). Only the generator reads it. | `#L10-L15` |
| `microbatch_minutes` | Integer | `15` | Micro-batch interval (stated note `#L20`). The schedule is set outside Git (section 6.2). | `#L16-L21` |
| `key_vault_uri` | String | a Key Vault URI | Read by `secret()` in `nb_silver_lib`. | `#L22-L27` |
| `salt_secret` | String | a secret name | Name of the pseudonymisation salt secret. Read by `pseudo_salt()`. | `#L28-L33` |
| `nebius_base_url` | String | the Nebius API base URL | Read by `nb_silver_review`. The key and model are secrets. | `#L34-L39` |

The `salt_secret` and `key_vault_uri` values are not secrets themselves. The note says the salt is a Key Vault secret (`#L32`).

### 10.2 Value sets (`valueSets/*.json`)

Order of value sets: dev, test, prod (`settings.json#L3-L7`).

| Value set | Overrides | Why (label) |
|---|---|---|
| `dev.json` (`#L4-L9`) | `env_name = dev` only. | Dev keeps the default 5 percent sample (stated: SPEC section 2, Dev uses a 5% sample). |
| `test.json` (`#L4-L17`) | `env_name = test`, `sample_fraction = 1.0`, `salt_secret = pseudo-salt-test`. | Test runs the full replay (stated: SPEC section 2 and 4). A separate salt per environment (inferred). |
| `prod.json` (`#L4-L17`) | `env_name = prod`, `sample_fraction = 1.0`, `salt_secret = pseudo-salt-prod`. | Prod runs the full replay (stated). |

Because `salt_secret` differs per environment, the same customer gets a different pseudonym in each environment (inferred from the value set). Changing the salt changes every pseudonym once (stated, `nb_silver_lib.Notebook#L88-L89`).

### 10.3 Settings

`settings.json` (`#L3-L7`) only lists the value set order.

---

## 11. `tests/contracts/`: contract tests

No Fabric access is needed unless a variable is set. The live tests are skipped by default.

### 11.1 `tests/contracts/test_contracts.py` (static, no Fabric)

| Test | Lines | What it guards |
|---|---|---|
| `test_contracts_exist` | `#L42-L43` | At least 40 contracts. |
| `test_required_fields_and_naming` | `#L46-L57` | Required fields, semver version, owner (DS owns `pred_*` and `rec_*`), layer matches folder, `scd` and `load` values. |
| `test_columns_valid` | `#L60-L67` | No duplicate column names, snake_case, allowed types, boolean nullable. |
| `test_keys_exist_and_not_null` | `#L70-L76` | Keys and partition columns exist, key columns NOT NULL. |
| `test_foreign_keys_resolve` | `#L79-L88` | FK column exists, target table and column exist, and a gold fact must point to a dim's surrogate key. |
| `test_scd2_columns` | `#L91-L95` | SCD2 tables have `valid_from, valid_to, is_current, row_hash`. |
| `test_dimensions_have_unknown_member` | `#L98-L100` | Every gold dim has `unknown_member: true`. |
| `test_delta_properties` | `#L103-L113` | 7 and 2 day retention; Silver and Gold have CDF. Shortcut tables must have a retention note. |
| `test_lineage_metadata` | `#L116-L122` | Bronze has the three ingest columns. Silver and Gold have `_updated_at` and `_run_id`. |
| `test_no_pii_in_gold` | `#L125-L127` | No Gold column marked `pii`. |
| `test_every_spec_gold_table_has_contract` | `#L130-L136` | Every Gold table named in SPEC.md has a contract. |
| `test_bronze_shortcuts_match_sql_ddl` | `#L139-L162` | A shortcut's column list equals the SQL table's columns, parsed from `CREATE TABLE` blocks (`#L139-L150`). |

### 11.2 `tests/contracts/test_ddl_rendered.py`

Runs `render_ddl.py --check`. Fails if committed notebooks are stale (`#L9-L12`). This catches a contract change that was not re-rendered. It does not catch edits made by hand that match the render.

### 11.3 `tests/contracts/test_deployed_schema.py` (live, skipped by default)

Enabled by setting `SHOPPULSE_SCHEMA_WORKSPACE` (`#L4-L8`, `#L20-L21`).

| Test | Lines | What it guards |
|---|---|---|
| `onelake` fixture | `#L30-L55` | Opens Delta tables in OneLake with the storage token. |
| `test_table_matches_contract` | `#L62-L80` | Each non-shortcut table: column present, type, nullability, partition columns, Delta properties, contract version, and each CHECK constraint name present (`#L79-L80`). |
| `test_bronze_shortcuts_exist` | `#L83-L87` | Shortcut names exist in `lh_bronze`. |
| `test_gold_ml_shortcuts_exist` | `#L90-L94` | `lh_ml` tables have shortcuts in `lh_gold`. |

Watch: the constraint test checks names only (W4).

### 11.4 `tests/contracts/test_writeback.py` (static)

| Test | Lines | What it guards |
|---|---|---|
| `test_procedure_parameters_match_the_app` | `#L34-L38` | Procedure parameters equal the list the app sends, plus `changed_by`. |
| `test_writer_role_is_execute_only` | `#L41-L46` | The only grant to `wb_writer` is EXECUTE on the `wb` schema. No `ALTER ROLE`, `sp_addrolemember` or `CREATE USER` in the script. |
| `test_gold_copy_has_no_changed_by_and_mirrors_bronze` | `#L49-L57` | Gold write-back columns equal the Bronze columns minus `changed_by` and `valid_to`, with `valid_from` renamed to `changed_at`. No PII. |
| `test_app_categories_are_known_categories` | `#L60-L71` | Categories in the app fixtures are known categories. Skipped if the fixture file is missing. Imports `generator.categories_de` (out of scope). |

### 11.5 `tests/contracts/test_writeback_sqldb.py` (live, skipped by default)

Runs the three write-back procedures on a deployed `sqldb_shop` in the feature workspace (`#L3-L5`, `#L21-L22`).

| Test | Lines | What it checks |
|---|---|---|
| `test_good_call_inserts_then_updates_and_adds_history` | `#L74-L84` | Two calls leave one current row and one more history row. |
| `test_bad_call_fails_with_the_check_error` | `#L87-L92` | Each bad input fails with the named CHECK. |
| `test_missing_changed_by_is_refused` | `#L95-L98` | Blank `changed_by` is refused. |
| `test_wb_writer_holds_execute_and_nothing_else` | `#L101-L109` | Permission catalogue: `wb_writer` has EXECUTE on `wb` and no other grant. |

Watch: the calls run as the workspace identity, which is db_owner (`#L7-L8`). So the calls do not prove what `wb_writer` can do. Only the catalogue test does (W18).

Test data uses the prefix `ZZ-TEST` and is never deleted (`#L9`, stated).

---

## 12. `tests/pipelines/`: data path tests

These tests cover the data path. Several import the `generator/` package, which is outside this part. The tests are described, not reviewed in depth.

| File | Lines of interest | What it guards |
|---|---|---|
| `test_silver_lib.py` | `#L17-L177` | Static checks of the Silver and Gold notebooks: `%run` is the first cell (`#L51-L58`); the loaders' keys equal the contract keys (`#L81-L88`); incremental loaders' merge keys equal key plus partition (`#L91-L98`); `MACRO_REGION` equals the generator's map (`#L40-L41`) and the contract text (`#L44-L48`); movement signs cover the Bronze event types (`#L101-L106`); `customer_unique_id` only inside `sha2()` (`#L109-L113`); each `.platform` display name matches the folder (`#L116-L124`); Gold dims match contracts (`#L131-L144`); no unknown PII in Gold (`#L147-L156`); fact keys match contracts (`#L159-L166`); LLM topics and labels match the contract (`#L169-L172`); `build_fact_review` has no free text (`#L175-L177`). |
| `test_silver_fabric.py` | `#L25-L32` | Runs the Fabric selftest through `infra/ci/run_notebooks.py` when `SHOPPULSE_PIPELINE_WORKSPACE` is set. Live. |
| `test_microbatch.py` | `#L19-L53` | Step order (`#L19-L23`); write-back tables are in change detection (`#L26-L28`); every step is a notebook in the repo (`#L31-L33`; it has an exception for `nb_silver_review` that is not needed, since the folder exists); every Bronze table a Silver contract reads is in change detection (`#L36-L43`); schedule payload (`#L46-L53`). |
| `test_writeback_udf.py` | `#L23-L186` | Runs the UDF with a fake `fabric.functions` and a fake connection (`#L27-L55`). Delivery flag passes the signed-in user (`#L87-L93`). Parameters for the other two (`#L96-L104`). A CHECK error becomes a message, not a stack trace, and rolls back (`#L107-L114`). No user means no write (`#L117-L121`). `changed_by` is never a parameter (`#L124-L127`). No DML or secrets in the source (`#L130-L133`). Signatures match the app adapter in camelCase (`#L136-L150`). Procedures exist in DDL (`#L153-L157`). Gold columns and keys match contracts (`#L160-L186`). |
| `test_preload.py` | `#L9-L76` | Generator replay start: preloaded orders cover what ticks resend, foreign keys hold, milestones after the start are hidden, reviews only before the start. Generator-side. |
| `test_stock.py` | `#L15-L108` | Generator stock logic: on-hand never negative during replay, expedited replenishment, returns add stock, receipt IDs are deterministic and match the Bronze contract. Generator-side. |
| `test_anomaly_fn.py` | `#L36-L117` | Injector behaviour offline (`#L36-L68`). The KQL function exists in the schema with the documented signature and no hard-coded IDs (`#L71-L75`). Live check that each injected window gets a flag (`#L97-L117`), enabled by `ANOMALY_AGENT`. |
| `test_e2e_sql.py` | `#L16-L38` | Lakehouse check queries take two window parameters (`#L16-L20`); silver checks only with the flag (`#L23-L26`); tables referenced by the queries exist as contracts (`#L29-L33`); the e2e module does not import deltalake (`#L36-L38`). Generator-side. |
| `test_generator.py` | `#L18-L342` | Unit tests for the generator. Relevant to the data path: output columns equal the Bronze contracts (`#L89-L91`); reference outputs equal the contracts (`#L227-L230`); the MERGE SQL only updates changed rows (`#L234-L241`); eventstream definitions are portable (`#L280-L293`); the KQL schema matches the event contracts by column name (`#L296-L301`); event payloads encode to JSON (`#L304`). Other tests are generator internals. |
| `test_scoring_pipeline.py` | `#L36-L131` | Machine learning scoring pipeline (out of scope for this part). Step order, retry and skip logic, pipeline wiring, schedule. |

Fixture file `tests/pipelines/fixtures/anomaly_injections.csv`: one row per injected window with agent, kind (spike or drop), warehouse, window, factor, baseline and added or removed counts (`#L1-L4`). Rows are appended by the generator (stated, `kql/README.md#L17-L18`).

---

## 13. Watch out (consolidated)

Each item gives the evidence. "Confirmed" means it follows from the code I read. "Inferred" means it is my reasoning about the consequence. "Untested" means no test covers it.

| ID | Where | What | Status |
|---|---|---|---|
| W1 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L138-L142` | `sync()` deletes every target row whose key is not in the good set. `apply()` passes only good rows (`#L159`). A row that starts failing a check is removed from the table, not kept in quarantine. An empty or short source also removes everything, because there is no guard on source size. The deletion is the GDPR path for Silver and Gold master data. | Confirmed in code. Consequence (row removed, no guard) inferred. Untested. |
| W2 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L156-L158` | `apply()` appends bad rows to `_quarantine_<table>` on every run. The same bad rows are read again each full run, so the quarantine table grows with duplicates. Compare `incremental_apply()` (`#L247-L248`), which inserts only new keys. | Confirmed in code. Growth inferred. |
| W3 | `fabric/data/nb_silver_selftest.Notebook/notebook-content.py#L26-L27` vs `#L459`, `#L463` | Header says the selftest never writes to `ops.run_log`. The code writes `selftest` rows to the real run log through `ctx.run_log` (`#L52` of the lib). | Confirmed doc/code mismatch. |
| W4 | `contracts/_tools/render_ddl.py#L164-L168`; `tests/contracts/test_deployed_schema.py#L79-L80` | A CHECK constraint is added only if one with the same name is missing. If a contract changes the expression but keeps the name, the table is never updated, and the deployed-schema test checks only the name. Silent drift. | Confirmed in code. |
| W5 | `sql/01_shop_oltp.sql`, `sql/02_writeback_temporal.sql` (every `IF OBJECT_ID ... IS NULL CREATE TABLE`) | The SQL DDL is create-if-missing. A column change in `sql/` does not alter an existing table. Nothing in the generator emits `ALTER` for SQL tables. | Confirmed in code. Consequence inferred. Untested. |
| W6 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L38`, `#L94-L96` | In feat and dev, if the salt cannot be read, the code uses a fixed placeholder string stored in Git. Anyone with the repo can compute those pseudonyms. Stated as a non-prod fallback (`#L87-L89`). | Confirmed. Risk inferred. |
| W7 | `fabric/data/nb_ingest_ref.Notebook/notebook-content.py#L72-L75` | Quarantine rows are appended on every run, so re-runs duplicate them. The header's idempotent claim (`#L19`) covers the target table only. | Confirmed. |
| W8 | `fabric/data/nb_ingest_events.Notebook/notebook-content.py#L95-L99` | The row count of the whole target table is computed twice per flow per run to get the inserted number. This costs compute on a shared F2 capacity. | Confirmed in code. Cost inferred. |
| W9 | `fabric/data/nb_silver_microbatch.Notebook/notebook-content.py#L67-L70` | The step count is written to the `rows_out` column of `ops.run_log`. The column is for rows, not steps. | Confirmed in code. Meaning of the column inferred. |
| W10 | `fabric/data/nb_silver_microbatch.Notebook/notebook-content.py#L52-L57` | Change detection reads the Delta version of each Bronze table, including the mirrored shortcuts for shop and write-back tables. If a mirror or shortcut update does not move the Delta version, Silver and Gold are skipped without a warning. | Untested. Inferred risk. |
| W11 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L316`, `sql/01_shop_oltp.sql#L18` | `first_seen_at` (used as `first_order_date` in `dim_customer`) is the `created_at` column, which defaults to the database insert time. Whether that equals the order date depends on how the replayer inserts customers. Not checked here. | Open question. |
| W12 | `contracts/gold/dim_date.yml#L10` vs `contracts/_tools/render_ddl.py#L231-L235` | The contract says dim_date uses `silver.holiday`. The generator builds holidays in code and never reads `silver.holiday`. Two sources can drift. | Confirmed doc/code mismatch. |
| W13 | `contracts/bronze/ref_geography_de.yml#L10`, `contracts/bronze/ref_holiday_de.yml#L10` | Both name a Data Pipeline `pl_ref_load`. No such item exists in `fabric/data` at this snapshot. The reference files are uploaded by `generator/onelake.py` (`git grep` shows `generator/onelake.py#L75`). | Confirmed doc mismatch. |
| W14 | `fabric/data/kqldb_shoppulse.KQLDatabase/DatabaseSchema.kql#L2-L3` vs `contracts/bronze/wms_event.yml#L27`, `contracts/bronze/carrier_event.yml#L26` | `event_date` is `datetime` in KQL and `date` in the contract. `test_kql_schema_matches_event_contracts` (`tests/pipelines/test_generator.py#L296-L301`) checks column names only. | Confirmed. Effect inferred. |
| W15 | `contracts/bronze/wms_event.yml#L10`, `contracts/bronze/carrier_event.yml#L10` | Contract text says `es_wms` and `es_carrier`. The items are `es-wms` and `es-carrier`. Cosmetic, but it can mislead someone searching. | Confirmed. |
| W16 | `contracts/silver/wms_movement.yml` and `contracts/silver/shipment_event.yml` (`load: merge`) vs `fabric/data/nb_silver_events.Notebook/notebook-content.py#L25` (insert-only) | The contract says merge. The code is insert-only. The tests check keys but not load style. | Confirmed doc mismatch. |
| W17 | `fabric/data/udf_writeback.UserDataFunction/function_app.py#L50` (outside the try at `#L51`); `resources/functions.json#L8`; `definition.json#L13-L15` | If `connection.connect()` fails, the exception escapes the function instead of returning `saved: false`. The functions also have anonymous auth and a public endpoint. The safety rests on the user check at `#L27-L32` and on Fabric's own auth. | Confirmed in code. Impact on the app inferred. Verify that only signed-in Fabric callers can reach it. |
| W18 | `tests/contracts/test_writeback_sqldb.py#L7-L8` | The live test calls run as db_owner, so the calls do not prove what `wb_writer` can do. Only the permission-catalogue test does. | Confirmed by its own docstring. |
| W19 | `fabric/data/nb_ingest_ref.Notebook/notebook-content.py#L63` vs `nb_ingest_events.Notebook/notebook-content.py#L82` | `_ingested_at` means a load clock in the ref ingest and the Eventstream enqueue time in the events ingest. Same column name, different meaning. | Confirmed in code. |
| W20 | `fabric/data/nb_gold_load_facts.Notebook/notebook-content.py#L6` | Facts are recomputed in full every run. Simple and correct, but cost grows with the data. Stated trade-off. | Stated. |
| W21 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L542-L548` | `scd2_key()` uses a range join. If two versions of the same key overlap in time, a fact row is duplicated. No test covers overlap. | Untested. Inferred risk. |
| W22 | `fabric/data/nb_ingest_events.Notebook/notebook-content.py#L52-L56` | The watermark is read as text and compared as text in SQL (`max` on a string). Same ISO format makes this work. A value with or without fractional seconds could sort wrongly. | Inferred. Low risk. |
| W23 | `silver._llm_cache`, `silver._quarantine_*`, `gold._quarantine_wb_*`, `bronze._quarantine_*` | These tables have no contracts and no test. Their schema is whatever the first write produces. | Confirmed in code (no contract). |
| W24 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L313` | Silver `customer` keeps `customer_id`, `postal_code`, `city` and `region_code`. Together these are quasi-identifiers, even with the pseudonym. SPEC says customer IDs are pseudonymised in Silver. Whether this matches the GDPR decision is for the owner to confirm. | Open question. |
| W25 | `fabric/data/nb_silver_lib.Notebook/notebook-content.py#L529` | `date_format` and `hour` use the Spark session time zone. If the session time zone is not the one the timestamps were written in, date keys and time keys can shift. | Untested. Inferred risk. |
| W26 | `fabric/data/nb_gold_load_dims.Notebook/notebook-content.py#L9` and `nb_silver_lib.Notebook#L414` | A postal code missing from geography gives `geography_key = -1` silently. The row is not quarantined. This is stated. The effect on reports is inferred. | Stated behaviour. Watch the -1 count. |
| W27 | `tests/pipelines/test_microbatch.py#L31-L33` | Exception for `nb_silver_review` is not needed, because the folder exists. Harmless. | Cosmetic. |

---

## 14. Not covered and not verified

- **Not run:** no test, notebook or generator was run. Everything above comes from reading the snapshot.
- **Not diffed:** the committed `nb_ddl_*` notebooks were not compared with a fresh render. Section 7 explains the generator, not the output.
- **Out of scope for this part:** `generator/`, `nb_gold_load_scoring`, `nb_ml_*`, `pl_ml_scoring`, the Fabric App, the lakehouse item metadata. Where a test imports them, I described the test only.
- **Not read on purpose:** `infra/secrets` and any `.env` file. Nothing was sent to Fabric, Azure or GitHub.
- **Not read from disk:** all code came from `git show 6d52c45`. The working tree is on another branch.
- **Pseudonym salt:** the value used in production is in Key Vault. I did not check its configuration.
- **Identifiers:** tenant IDs, subscription IDs and item GUIDs are not copied into this file. Look them up at the paths given.
