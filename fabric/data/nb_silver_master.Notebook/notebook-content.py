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

# nb_silver_master (owner: DE1, issue #35)
# Master data Bronze (SQL DB mirror) -> Silver, MERGE on the business key:
# - silver.customer <- bronze.shop_customer. customer_unique_id (PII) is replaced by
#   customer_pseudo_id = sha2(customer_unique_id + salt, 256); the salt is read at runtime, never stored.
# - silver.product  <- bronze.shop_material + bronze.ref_category_translation (category_en 'unknown' if missing,
#   volume_cm3 = length x height x width).
# - silver.seller   <- bronze.shop_vendor.
# Customer and seller rows whose postal_code is not in silver.geography are quarantined (FK check),
# so run nb_silver_ref first. Keys deleted in the SQL DB are deleted here too (GDPR deletion flow step 2).
ctx = Ctx("nb_silver_master", "smst")
salt = pseudo_salt(ctx)
geography = spark.read.format("delta").load(ctx.silver_path("geography"))
results = [
    load_table(ctx, "customer", lambda: build_customer(ctx.bronze_table("shop_customer"), geography, salt), ["customer_id"]),
    load_table(ctx, "product", lambda: build_product(ctx.bronze_table("shop_material"),
                                                     ctx.bronze_table("ref_category_translation")), ["product_id"]),
    load_table(ctx, "seller", lambda: build_seller(ctx.bronze_table("shop_vendor"), geography), ["seller_id"]),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
