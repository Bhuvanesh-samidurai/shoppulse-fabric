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

# nb_silver_orders (owner: DE1, issue #36)
# Shop transactions Bronze (SQL DB mirror) -> Silver, MERGE on the contract key:
# silver.sales_order, silver.order_line (net / VAT / gross EUR), silver.payment.
# Full compare every run, not a changed_at watermark: changed_at is business time (for items it is the
# shipping limit, days ahead), so a watermark on it would skip rows. The MERGE writes only rows that changed
# (an order re-sent at a later milestone updates its row), so the Change Data Feed stays incremental for Gold.
# FK checks: order -> customer, warehouse; line -> order, product, seller; payment -> order.
# Run after nb_silver_master; run nb_silver_events after this.
ctx = Ctx("nb_silver_orders", "sord")
silver = lambda t: spark.read.format("delta").load(ctx.silver_path(t))
results = [
    load_table(ctx, "sales_order", lambda: build_sales_order(ctx.bronze_table("shop_sales_order_header"),
                                                             silver("customer"), silver("warehouse")), ["order_id"]),
    load_table(ctx, "order_line", lambda: build_order_line(ctx.bronze_table("shop_sales_order_item"), silver("sales_order"),
                                                           silver("product"), silver("seller")), ["order_id", "item_no"]),
    load_table(ctx, "payment", lambda: build_payment(ctx.bronze_table("shop_payment"), silver("sales_order")),
               ["order_id", "payment_seq"]),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
