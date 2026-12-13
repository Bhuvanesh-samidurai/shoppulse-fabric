# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_silver_microbatch (owner: DE1, issue #41)
# The 15-minute micro-batch: Bronze ingest -> Silver -> Gold, all in ONE Spark session (F2: a pipeline with one
# notebook activity per step would start a session per step and take longer than the interval).
# - Runs the steps strictly in order with notebookutils.notebook.runMultiple; the first failure stops the rest.
# - Skips Silver and Gold when no Bronze table changed since the last succeeded batch (Delta versions are
#   compared and stored in ops.run_log, target ops.microbatch). Ingest always runs (it is cheap).
# - Schedule: off by default (Fabric keeps schedules outside Git). Switch it on together with the replayer:
#   python -m generator.schedule on|off|status --workspace <ws> (see generator/README.md).
import datetime as dt
import json
import uuid

import notebookutils
from delta.tables import DeltaTable
from pyspark.sql import functions as F

INGEST = ["nb_ingest_events"]
STEPS = ["nb_silver_ref", "nb_silver_master", "nb_silver_orders", "nb_silver_events", "nb_silver_review",
         "nb_gold_load_dims", "nb_gold_load_facts", "nb_gold_load_wb"]
BRONZE_TABLES = ["wms_event", "carrier_event", "shop_customer", "shop_material", "shop_vendor", "shop_sales_order_header",
                 "shop_sales_order_item", "shop_payment", "shop_review", "ref_geography_de", "ref_holiday_de",
                 "ref_category_translation", "wb_reorder_policy", "wb_forecast_override", "wb_delivery_flag"]
TIMEOUT_S = 1800

RUN_ID = "mb-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
WS = notebookutils.runtime.context["currentWorkspaceId"]
ENV = notebookutils.variableLibrary.get("$(/**/vl_shoppulse/env_name)")
root = lambda lh: f"abfss://{WS}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lh)['id']}"
BRONZE, RUN_LOG = root("lh_bronze"), root("lh_silver") + "/Tables/ops/run_log"


def dag(names):
    acts, prev = [], None
    for n in names:
        acts.append({"name": n, "path": n, "timeoutPerCellInSeconds": TIMEOUT_S, "dependencies": [prev] if prev else []})
        prev = n
    return {"activities": acts, "concurrency": 1}


def bronze_versions():
    out = {}
    for t in BRONZE_TABLES:
        path = f"{BRONZE}/Tables/dbo/{t}"
        out[t] = DeltaTable.forPath(spark, path).history(1).select("version").first()[0] if DeltaTable.isDeltaTable(spark, path) else None
    return out


def last_versions():
    row = (spark.read.format("delta").load(RUN_LOG)
           .filter((F.col("target_table") == "ops.microbatch") & (F.col("status") == "succeeded") & F.col("watermark").isNotNull())
           .orderBy(F.col("ended_at").desc()).select("watermark").first())
    return json.loads(row[0]) if row else None


def log(status, started, versions=None, error=None, steps=0):
    row = [(RUN_ID, "ops.microbatch", "nb_silver_microbatch", ENV, started, dt.datetime.now(dt.UTC).replace(tzinfo=None), status,
            None, steps, None, json.dumps(versions) if versions else None, error)]
    spark.createDataFrame(row, spark.read.format("delta").load(RUN_LOG).schema).write.format("delta").mode("append").save(RUN_LOG)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
try:
    notebookutils.notebook.runMultiple(dag(INGEST))
    now = bronze_versions()
    if now == last_versions():
        log("succeeded", started, now, steps=len(INGEST))
        print("no Bronze change since the last batch: Silver and Gold skipped")
    else:
        notebookutils.notebook.runMultiple(dag(STEPS))
        log("succeeded", started, now, steps=len(INGEST) + len(STEPS))
        print(f"micro-batch done: {', '.join(INGEST + STEPS)}")
except Exception as e:
    log("failed", started, error=str(e)[:2000])
    raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
