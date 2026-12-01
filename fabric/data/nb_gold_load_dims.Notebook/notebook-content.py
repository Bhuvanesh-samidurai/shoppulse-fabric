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

# nb_gold_load_dims (owner: DE1, issue #39)
# Silver -> Gold dimensions. Surrogate keys xxhash64(business key); the -1 unknown member (seeded by
# nb_ddl_40_gold) is never touched. dim_date and dim_time stay with nb_ddl_40_gold.
# - SCD1 (compare-MERGE): dim_geography first (the others look up geography_key), then dim_seller,
#   dim_warehouse, dim_carrier. A postal code missing in dim_geography gives geography_key -1.
# - SCD2 (staged MERGE, see nb_silver_lib): dim_customer per person (customer_pseudo_id; tracked: geography,
#   region, first order date) and dim_product (tracked: category, weight, volume, VAT rate).
# Run after the Silver loads (nb_silver_ref, nb_silver_master).
ctx = Ctx("nb_gold_load_dims", "gdim")
silver = lambda t: ctx.table("silver", t)
gold = lambda t: ctx.table("gold", t)
scd1 = lambda table, build, key, sk: load_table(ctx, table, build, key, layer="gold", protect=f"t.`{sk}` = -1")
results = [
    scd1("dim_geography", lambda: build_dim_geography(silver("geography")), ["postal_code"], "geography_key"),
    scd1("dim_seller", lambda: build_dim_seller(silver("seller"), gold("dim_geography")), ["seller_id"], "seller_key"),
    scd1("dim_warehouse", lambda: build_dim_warehouse(silver("warehouse"), gold("dim_geography")), ["warehouse_code"], "warehouse_key"),
    scd1("dim_carrier", lambda: build_dim_carrier(silver("carrier")), ["carrier_code"], "carrier_key"),
    load_scd2(ctx, "dim_customer", lambda: build_dim_customer(silver("customer"), gold("dim_geography")),
              "customer_pseudo_id", "customer_key", DIM_CUSTOMER_TRACKED),
    load_scd2(ctx, "dim_product", lambda: build_dim_product(silver("product")), "product_id", "product_key", DIM_PRODUCT_TRACKED),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
