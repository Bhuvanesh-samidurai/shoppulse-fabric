# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_gold_load_scoring (owner: DE1, issue #96)
# Daily scoring after the Gold load: runs the DS notebooks in dependency order in ONE Spark session (F2 allows one
# session; a pipeline with one notebook activity per step would start six). Called by pl_ml_scoring.
#   delivery features -> delivery score -> demand features -> demand score -> reorder -> carrier rank
#   (forecast before reorder, delay before carrier; training notebooks are not part of the daily run).
# - Each step: up to RETRIES retries with exponential backoff, but only for transient errors (timeouts, throttling,
#   session loss). Any other error fails the step at once, loudly.
# - Every step writes one ops.run_log row (target = its lh_ml output table, rows_out = rows in that table after the step).
# - The first failed step stops the run: later steps are skipped (not logged: run_log has no 'skipped' status) and the
#   notebook raises, so the pipeline run shows Failed.
# - The DS notebooks are idempotent (MERGE or overwrite of the same rows), so a second run leaves the row counts unchanged.
# - Schedule: off by default (Fabric keeps schedules outside Git): python -m generator.schedule on --item scoring ...
import datetime as dt
import re
import time
import uuid

import notebookutils

STEPS = ["nb_ml_delivery_features", "nb_ml_delivery_score", "nb_ml_demand_features", "nb_ml_demand_score",
         "nb_ml_reorder_run", "nb_ml_carrier_rank"]
OUTPUTS = {"nb_ml_delivery_features": "ml_delivery_features", "nb_ml_delivery_score": "pred_delivery_delay",
           "nb_ml_demand_features": "ml_demand_features", "nb_ml_demand_score": "pred_demand_forecast",
           "nb_ml_reorder_run": "rec_reorder", "nb_ml_carrier_rank": "rec_carrier"}
TIMEOUT_S = 3600
RETRIES = 3
BACKOFF_S = 30  # 30 s, 60 s, 120 s
TRANSIENT = re.compile(r"timed? ?out|timeout|throttl|too many requests|\b429\b|\b50[234]\b|temporar|connection (reset|aborted)|"
                       r"session .*(dead|lost|expired|not found)|livy|capacity", re.IGNORECASE)

RUN_ID = "scoring-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
WS = notebookutils.runtime.context["currentWorkspaceId"]
ENV = notebookutils.variableLibrary.get("$(/**/vl_shoppulse/env_name)")
root = lambda lh: f"abfss://{WS}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lh)['id']}"
ML, RUN_LOG = root("lh_ml"), root("lh_silver") + "/Tables/ops/run_log"


def is_transient(message):
    return bool(TRANSIENT.search(message or ""))


def run_steps(steps, run, log, sleep=time.sleep):
    """Run steps in order. run(step) raises on failure; log(step, started, status, error) records the outcome.
    Returns {"failed": step or None, "skipped": [steps not run], "retries": {step: n}}."""
    retries = {}
    for i, step in enumerate(steps):
        started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
        attempt = 0
        while True:
            try:
                run(step)
                break
            except Exception as e:  # noqa: BLE001 - classified below, then re-raised by the caller as one error
                message = str(e)
                if attempt < RETRIES and is_transient(message):
                    attempt += 1
                    print(f"{step}: transient error, retry {attempt}/{RETRIES} in {BACKOFF_S * 2 ** (attempt - 1)} s: {message[:200]}")
                    sleep(BACKOFF_S * 2 ** (attempt - 1))
                    continue
                skipped = steps[i + 1:]
                log(step, started, "failed", f"{message[:1500]} | later steps skipped: {', '.join(skipped) or 'none'}")
                retries[step] = attempt
                return {"failed": step, "skipped": skipped, "retries": retries}
        retries[step] = attempt
        log(step, started, "succeeded", None)
    return {"failed": None, "skipped": [], "retries": retries}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def table_rows(name):
    try:
        return spark.read.format("delta").load(f"{ML}/Tables/dbo/{name}").count()
    except Exception:  # noqa: BLE001 - the table may not exist yet when its step failed
        return None


def log_step(step, started, status, error):
    out = OUTPUTS[step]
    row = [(RUN_ID, f"lh_ml.{out}", step, ENV, started, dt.datetime.now(dt.UTC).replace(tzinfo=None), status,
            None, table_rows(out), None, None, error)]
    spark.createDataFrame(row, spark.read.format("delta").load(RUN_LOG).schema).write.format("delta").mode("append").save(RUN_LOG)


result = run_steps(STEPS, lambda step: notebookutils.notebook.run(step, TIMEOUT_S), log_step)
print(result)
if result["failed"]:
    raise RuntimeError(f"scoring failed at {result['failed']}; skipped: {', '.join(result['skipped']) or 'none'}")
print({s: table_rows(OUTPUTS[s]) for s in STEPS})

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
