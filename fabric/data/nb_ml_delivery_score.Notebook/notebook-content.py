# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_delivery_score (owner: DS, issue #91)
# Scores every order that is not yet delivered, canceled, failed or returned with the latest registered model of
# its stage (shipped orders: delivery_delay_shipped, the rest: delivery_delay_purchase) and MERGEs into
# lh_ml.pred_delivery_delay on delivery_key. Idempotent: the same features and model give the same rows;
# only scored_at, _updated_at and _run_id change. Rows of orders that later leave the open state keep their
# last score. Run after nb_ml_delivery_features.
import datetime as dt
import json
import traceback
import uuid

import mlflow
import pandas as pd
from delta.tables import DeltaTable
from mlflow.tracking import MlflowClient
from pyspark.sql import functions as F

OPEN_STATES = ["open", "picked", "packed", "shipped"]
MODELS = {"purchase": "delivery_delay_purchase", "shipped": "delivery_delay_shipped"}

ws_id = notebookutils.runtime.context["currentWorkspaceId"]
ml_root = f"abfss://{ws_id}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get('lh_ml')['id']}"
run_id = "mlscore-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
scored_at = dt.datetime.now(dt.UTC).replace(tzinfo=None)
client = MlflowClient()


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_delivery_score.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

feats = (spark.read.format("delta").load(f"{ml_root}/Tables/dbo/ml_delivery_features")
         .where(F.col("delivery_status").isin(OPEN_STATES)).toPandas())
print("open orders to score:", len(feats))

parts = []
for stage, name in MODELS.items():
    versions = client.search_model_versions(f"name='{name}'")
    if not versions:
        raise RuntimeError(f"no registered model {name}: run nb_ml_delivery_train first (it needs enough data)")
    latest = max(versions, key=lambda v: int(v.version))
    booster = mlflow.lightgbm.load_model(f"models:/{name}/{latest.version}")
    local = mlflow.artifacts.download_artifacts(run_id=latest.run_id, artifact_path="meta.json")
    with open(local) as fh:
        meta = json.load(fh)
    rows = feats[feats["shipped_ts"].notna()] if stage == "shipped" else feats[feats["shipped_ts"].isna()]
    if rows.empty:
        continue
    X = rows[meta["features"]].copy()
    for c in meta["categorical"]:
        X[c] = pd.Categorical(X[c].astype(str), categories=meta["categories"][c])  # unseen value -> NaN
    prob = booster.predict(X)
    contrib = booster.predict(X, pred_contrib=True)[:, :-1]
    b = meta["bands"]
    part = rows[["delivery_key", "order_id", "warehouse_key", "carrier_key", "ship_to_geography_key",
                 "promised_date_key"]].copy()
    part["scoring_stage"] = stage
    part["late_probability"] = prob
    part["risk_band"] = pd.cut(prob, [-1, b["medium"], b["high"], 2], labels=["low", "medium", "high"]).astype(str)
    part["top_factor"] = [meta["features"][i] for i in abs(contrib).argmax(axis=1)]
    part["model_version"] = f"{name}/{latest.version}"
    parts.append(part)

scored = pd.concat(parts, ignore_index=True)
df = (spark.createDataFrame(scored)
      .withColumn("delivery_key", F.col("delivery_key").cast("bigint"))
      .withColumn("warehouse_key", F.col("warehouse_key").cast("bigint"))
      .withColumn("carrier_key", F.col("carrier_key").cast("bigint"))
      .withColumn("ship_to_geography_key", F.col("ship_to_geography_key").cast("bigint"))
      .withColumn("promised_date_key", F.col("promised_date_key").cast("int"))
      .withColumn("late_probability", F.col("late_probability").cast("double"))
      .withColumn("scored_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_updated_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_run_id", F.lit(run_id)))

target = f"{ml_root}/Tables/dbo/pred_delivery_delay"
if DeltaTable.isDeltaTable(spark, target):
    (DeltaTable.forPath(spark, target).alias("t").merge(df.alias("s"), "t.delivery_key = s.delivery_key")
     .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
else:
    df.write.format("delta").save(target)  # normally created by nb_ddl_40_gold
out = spark.read.format("delta").load(target)
print(f"{run_id}: scored {len(scored)}, table now {out.count()} rows")
out.groupBy("scoring_stage", "risk_band").count().orderBy("scoring_stage", "risk_band").show()

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
