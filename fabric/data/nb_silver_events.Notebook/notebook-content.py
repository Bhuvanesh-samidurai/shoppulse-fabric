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

# nb_silver_events (owner: DE1, issue #36)
# WMS and carrier events Bronze -> Silver, incremental and insert-only (events are immutable):
# - silver.wms_movement   <- bronze.wms_event (quantity_signed from event_type, see MOVEMENT_SIGN)
# - silver.shipment_event <- bronze.carrier_event
# Reads rows that landed in Bronze (data file time) after the last watermark in ops.run_log minus 10 minutes,
# so events delivered late after a capacity pause are not skipped; dedup on event_id.
# Events whose order / product is not in Silver yet are deferred to the next run (quarantined after 24 h).
# Run after nb_silver_orders.
ctx = Ctx("nb_silver_events", "sevt")
silver = lambda t: spark.read.format("delta").load(ctx.silver_path(t))
results = [
    load_incremental(ctx, "wms_movement", "wms_event",
                     lambda src: build_wms_movement(src, silver("product"), silver("warehouse")),
                     ["event_id"], ["event_id", "event_date"]),
    load_incremental(ctx, "shipment_event", "carrier_event",
                     lambda src: build_shipment_event(src, silver("sales_order"), silver("carrier")),
                     ["event_id"], ["event_id", "event_date"]),
]
for r in results:
    print(r)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
