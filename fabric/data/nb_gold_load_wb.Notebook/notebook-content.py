# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

%run nb_silver_lib

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# nb_gold_load_wb (owner: DE1, issue #166)
# Current write-back rows -> Gold: bronze.wb_<t> (mirror of sqldb_shop wb.<t>) -> gold.wb_<t>.
# - Contracts: contracts/gold/wb_*.yml (DE2). changed_by is personal data and is NOT copied; changed_at = valid_from.
# - Load = overwrite of the current state: the MERGE inserts new rows, updates changed rows and deletes rows that are
#   no longer in the source. Re-running with unchanged input changes nothing. Full history stays in the SQL DB
#   (FOR SYSTEM_TIME ALL).
# - Bad rows (a CHECK of the Gold table fails) go to gold._quarantine_wb_<t> with a reason; one ops.run_log row per table.
# Run after the Silver and Gold loads (any order; the wb tables do not depend on them).
ctx = Ctx("nb_gold_load_wb", "gwb")
load = lambda table, key: load_table(ctx, table, lambda: build_wb(table, ctx.bronze_table(table)), key, layer="gold")
results = [
    load("wb_reorder_policy", ["warehouse_code", "material_id"]),
    load("wb_forecast_override", ["category_code", "warehouse_code", "week_start"]),
    load("wb_delivery_flag", ["order_id"]),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
