# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# PARAMETERS CELL ********************

# nb_ai_explain_anomaly (owner: AI Engineer, issue #108)
# Called by the alert (Activator -> pipeline) with one anomaly row from kqldb_shoppulse.fn_orders_anomalies.
# Writes ONE row to lh_ai.ai_alert and returns JSON: {"send": bool, "explanation": str, ...}.
# - Storm guard: at most one alert per metric and warehouse per SUPPRESS_MINUTES (the row is still written, send=false).
# - Explanation = what, where, likely cause. Built from a TEMPLATE plus Gold context. If USE_AI is true and the notebook runs
#   under a user login (AI functions fail as a service principal), Fabric AI rewrites it; otherwise the template is sent.
#   explanation_kind records which one shipped. The cause is a hypothesis from context, never a confirmed fact.
# - No review text, no customer ids.

SRC_WS = "shoppulse-data-dev"
METRIC = "orders_per_minute"
SUPPRESS_MINUTES = 30
USE_AI = True
AI_MODEL = "gpt-5-mini"

# parameters passed by the alert
anomaly_ts = "2026-12-10T12:00:00Z"
warehouse_code = "HAM"
orders = 0
baseline = 0.0
score = 0.0
flag = 1

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pyspark.sql import functions as F

ws = notebookutils.runtime.context["currentWorkspaceName"]
ai_path = lambda t: f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/lh_ai.Lakehouse/Tables/dbo/{t}"
gold = lambda t: f"abfss://{SRC_WS}@onelake.dfs.fabric.microsoft.com/lh_gold.Lakehouse/Tables/dbo/{t}"
ALERTS = ai_path("ai_alert")
now = datetime.now(UTC)
kind_word = "spike" if int(flag) > 0 else "drop"


def suppressed(alerts_df):
    """True when a sent alert for the same metric and warehouse exists inside the suppression window."""
    cutoff = now - timedelta(minutes=SUPPRESS_MINUTES)
    return alerts_df.where((F.col("metric") == METRIC) & (F.col("warehouse_code") == warehouse_code)
                           & (F.col("send") == True) & (F.col("created_at") >= F.lit(cutoff))).limit(1).count() > 0


def template(ctx):
    ratio = (float(orders) / float(baseline)) if float(baseline) > 0 else None
    what = (f"Orders per minute at {ctx['warehouse_name']} ({warehouse_code}) show a {kind_word}: {int(orders)} orders in the minute "
            f"at {anomaly_ts}" + (f", {ratio:.1f}x the expected {float(baseline):.1f}." if ratio else "."))
    where = f"Affected: warehouse {ctx['warehouse_name']}; {ctx['open_orders']} orders there are still open or waiting to ship."
    if ctx["pick_to_ship_hours"] is not None:
        where += f" Average pick-to-ship is {ctx['pick_to_ship_hours']:.1f} h (all warehouses: {ctx['pick_to_ship_all']:.1f} h)."
    cause = ("Likely cause (hypothesis from context, not confirmed): "
             + ("a burst of simultaneous orders, for example a promotion, or a test injection."
                if int(flag) > 0 else "an upstream interruption of order intake or picking at this warehouse.")
             + (f" Carrier mix of open orders: {ctx['carrier_mix']}." if ctx["carrier_mix"] else ""))
    return f"{what} {where} {cause}"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

dim_w = spark.read.format("delta").load(gold("dim_warehouse")).where(F.col("warehouse_code") == warehouse_code).select("warehouse_key", "warehouse_name").limit(1).collect()
wk, wname = (dim_w[0]["warehouse_key"], dim_w[0]["warehouse_name"]) if dim_w else (None, warehouse_code)
fd = spark.read.format("delta").load(gold("fact_delivery"))
mine = fd.where(F.col("warehouse_key") == wk) if wk is not None else fd.limit(0)
open_n = mine.where(F.col("delivery_status").isin("open", "picked", "packed")).count()
p2s = mine.agg(F.avg("pick_to_ship_hours")).first()[0]
p2s_all = fd.agg(F.avg("pick_to_ship_hours")).first()[0]
mix = (mine.where(F.col("delivery_status").isin("open", "picked", "packed", "shipped")).join(
        spark.read.format("delta").load(gold("dim_carrier")).select("carrier_key", "carrier_name"), "carrier_key", "left")
       .groupBy("carrier_name").count().orderBy(F.desc("count")).limit(3).collect())
ctx = {"warehouse_name": wname, "open_orders": open_n, "pick_to_ship_hours": p2s, "pick_to_ship_all": p2s_all or 0.0,
       "carrier_mix": ", ".join(f"{r['carrier_name']} {r['count']}" for r in mix if r["carrier_name"])}
explanation, kind, model = template(ctx), "template", None

if USE_AI:
    try:  # AI functions need a user identity; under a service principal this raises and the template ships
        from synapse.ml.spark import aifunc
        from synapse.ml.spark.aifunc.DataFrameExtensions import AIFunctions  # noqa: F401

        aifunc.default_conf.set_deployment_name(AI_MODEL)
        prompt = ("Rewrite this operations alert for a fulfilment manager in exactly 3 short sentences: what happened, where, "
                  "and the likely cause. Keep every number and mark the cause as a hypothesis. No new facts.\n\n" + explanation)
        out = spark.createDataFrame([(prompt,)], ["p"]).ai.generate_response(prompt="{p}", is_prompt_template=True, output_col="r").first()["r"]
        if out and len(out.strip()) > 20:
            explanation, kind, model = out.strip(), "ai", AI_MODEL
    except Exception as e:  # noqa: BLE001
        print("AI rewrite skipped, sending template:", type(e).__name__)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

already = (spark.read.format("delta").load(ALERTS) if notebookutils.fs.exists(ALERTS) else None)
send = not (already is not None and suppressed(already))
row = [(str(uuid4()), METRIC, warehouse_code, str(anomaly_ts), int(flag), int(orders), float(baseline), float(score),
        explanation, kind, model, bool(send), now)]
cols = ["alert_id", "metric", "warehouse_code", "anomaly_ts", "flag", "orders", "baseline", "score",
        "explanation", "explanation_kind", "ai_model", "send", "created_at"]
spark.createDataFrame(row, cols).write.format("delta").mode("append").option("mergeSchema", "true").save(ALERTS)
print("send:", send, "| kind:", kind)
notebookutils.notebook.exit(json.dumps({"send": send, "explanation_kind": kind, "warehouse": warehouse_code, "explanation": explanation}))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
