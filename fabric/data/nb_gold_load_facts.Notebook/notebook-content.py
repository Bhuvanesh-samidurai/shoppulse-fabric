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

# nb_gold_load_facts (owner: DE1, issue #40)
# Silver + Gold dimensions -> Gold facts, full recompute + compare-MERGE (only changed rows are written):
# - fact_order_line, fact_payment: transaction facts.
# - fact_delivery: accumulating snapshot per order (pick / pack / ship / deliver fill in as events arrive;
#   carrier_key -1 until handover; OTIF flags).
# - fact_return: RETURN_RECEIPT movements, refund = gross amount of the order line.
# - fact_stock_snapshot: end-of-day stock per warehouse x product on days with a movement.
# SCD2 keys = version valid at purchase_ts; failed lookups -> -1. fact_review follows in #53 (after #37).
# Run after nb_gold_load_dims.
ctx = Ctx("nb_gold_load_facts", "gfct")
silver = lambda t: ctx.table("silver", t)
gold = lambda t: ctx.table("gold", t)
base = order_base(silver("sales_order"), silver("customer"), gold("dim_customer"), gold("dim_warehouse"),
                  gold("dim_geography")).cache()
fact = lambda table, build, key: load_table(ctx, table, build, key, layer="gold")
results = [
    fact("fact_order_line", lambda: build_fact_order_line(silver("order_line"), base, gold("dim_product"), gold("dim_seller")),
         ["order_id", "item_no"]),
    fact("fact_payment", lambda: build_fact_payment(silver("payment"), base), ["order_id", "payment_seq"]),
    fact("fact_delivery", lambda: build_fact_delivery(base, silver("order_line"), silver("wms_movement"),
                                                      silver("shipment_event"), gold("dim_carrier")), ["order_id"]),
    fact("fact_return", lambda: build_fact_return(silver("wms_movement"), silver("order_line"), base, gold("dim_product"),
                                                  gold("dim_warehouse")), ["event_id"]),
    fact("fact_stock_snapshot", lambda: build_fact_stock_snapshot(silver("wms_movement"), gold("dim_product"),
                                                                  gold("dim_warehouse")),
         ["snapshot_date_key", "warehouse_key", "product_key"]),
]
base.unpersist()
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
