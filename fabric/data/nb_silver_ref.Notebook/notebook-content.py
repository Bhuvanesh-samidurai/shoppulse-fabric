# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

get_ipython().run_line_magic("run", "nb_silver_lib")  # same as %run; keeps the file valid Python

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# nb_silver_ref (owner: DE1, issue #35)
# Reference data Bronze -> Silver: silver.geography (adds macro_region), silver.holiday.
# Contract load style is overwrite; implemented as a full-sync MERGE (same end state, but a re-run with
# unchanged input changes 0 rows, so the Change Data Feed stays quiet for Gold).
# silver.warehouse and silver.carrier are seeded by nb_ddl_30_silver; nothing to load.
# Run before nb_silver_master (customer and seller check their postal_code against silver.geography).
ctx = Ctx("nb_silver_ref", "sref")
results = [
    load_table(ctx, "geography", lambda: build_geography(ctx.bronze_table("ref_geography_de")), ["postal_code"]),
    load_table(ctx, "holiday", lambda: build_holiday(ctx.bronze_table("ref_holiday_de")), ["holiday_date", "scope"]),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
