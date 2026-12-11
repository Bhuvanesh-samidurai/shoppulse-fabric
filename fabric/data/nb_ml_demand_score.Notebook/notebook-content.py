# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_demand_score (owner: DS, issue #92)
# 28-day forecast per category x warehouse from the latest registered demand_forecast model, written with
# overwrite to lh_ml.pred_demand_forecast (contract load: overwrite, one run per table). Same features and
# model give the same rows; only scored_at, _updated_at and _run_id change.
#
# OVERRIDE RULE: rows of lh_bronze.wb_forecast_override take precedence over the model. A row holds a weekly
# quantity per category_code (= dim_product.category_en), warehouse_code and week_start (Monday). The quantity
# is split evenly over the 7 days of that week; each forecast day in the week gets override_qty = qty / 7 and
# final_qty = override_qty. Days without an override keep final_qty = forecast_qty. Only current rows count
# (valid_to in the future). A missing or empty override table is fine: override_qty stays null.
# Run after nb_ml_demand_train (and nb_ml_demand_features).
import datetime as dt
import json
import traceback
import uuid

import mlflow
import numpy as np
import pandas as pd
from delta.tables import DeltaTable
from mlflow.tracking import MlflowClient
from pyspark.sql import functions as F
from scipy.stats import poisson

ws_id = notebookutils.runtime.context["currentWorkspaceId"]
root = lambda lh: f"abfss://{ws_id}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lh)['id']}"
ml_root, bronze_root = root("lh_ml"), root("lh_bronze")
run_id = "mlfc-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
scored_at = dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_demand_score.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)


def apply_override(fc, ov):
    """fc: forecast rows with category_en, warehouse_code, target_date, forecast_qty. ov: current override rows
    with category_code, warehouse_code, week_start, override_qty. Adds override_qty (null if none) and final_qty."""
    fc = fc.copy()
    fc["week_start"] = fc["target_date"] - pd.to_timedelta(fc["target_date"].dt.dayofweek, unit="D")
    if len(ov):
        o = ov.rename(columns={"category_code": "category_en"})[["category_en", "warehouse_code", "week_start",
                                                                 "override_qty"]].copy()
        o["week_start"] = pd.to_datetime(o["week_start"])
        o["override_qty"] = o["override_qty"].astype(float) / 7.0
        fc = fc.merge(o.drop_duplicates(["category_en", "warehouse_code", "week_start"]),
                      on=["category_en", "warehouse_code", "week_start"], how="left")
    else:
        fc["override_qty"] = np.nan
    fc["final_qty"] = fc["override_qty"].fillna(fc["forecast_qty"])
    return fc.drop(columns="week_start")


# self-check on synthetic rows: a weekly 70 for week 2026-11-02 becomes 10 per day, other days keep the forecast
_fc = pd.DataFrame({"category_en": "toys", "warehouse_code": "MUC", "forecast_qty": 1.0,
                    "target_date": pd.to_datetime(["2026-11-01", "2026-11-02", "2026-11-08", "2026-11-09"])})
_ov = pd.DataFrame({"category_code": ["toys"], "warehouse_code": ["MUC"], "week_start": ["2026-11-02"],
                    "override_qty": [70]})
_res = apply_override(_fc, _ov)
assert _res["final_qty"].tolist() == [1.0, 10.0, 10.0, 1.0], _res
assert _res["override_qty"].isna().tolist() == [True, False, False, True]
assert apply_override(_fc, _ov.iloc[0:0])["final_qty"].tolist() == [1.0] * 4

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

client = MlflowClient()
versions = client.search_model_versions("name='demand_forecast'")
if not versions:
    raise RuntimeError("no registered model demand_forecast: run nb_ml_demand_train first (it needs enough data)")
latest = max(versions, key=lambda v: int(v.version))
booster = mlflow.lightgbm.load_model(f"models:/demand_forecast/{latest.version}")
with open(mlflow.artifacts.download_artifacts(run_id=latest.run_id, artifact_path="meta.json")) as fh:
    meta = json.load(fh)

feats = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/ml_demand_features").toPandas()
last_origin = feats["origin_date"].max()
rows = feats[feats["origin_date"] == last_origin].copy()
X = rows[meta["features"]].copy()
for c in meta["categorical"]:
    X[c] = pd.Categorical(X[c].astype(str), categories=meta["categories"][c])
champion = meta.get("champion", "lightgbm")
mu = np.clip(booster.predict(X), 0, None) if champion == "lightgbm" else rows["m28"].to_numpy()  # flat28: 28-day mean
version_label = f"demand_forecast/{latest.version}" + ("" if champion == "lightgbm" else ":flat28")
rows["forecast_qty"] = mu
rows["forecast_lower"] = poisson.ppf(0.1, np.maximum(mu, 1e-6))  # 10th / 90th percentile of a Poisson with the forecast mean
rows["forecast_upper"] = poisson.ppf(0.9, np.maximum(mu, 1e-6))
rows["forecast_lower"] = np.minimum(rows["forecast_lower"], mu)
rows["forecast_upper"] = np.maximum(rows["forecast_upper"], mu)

ov_path = f"{bronze_root}/Tables/dbo/wb_forecast_override"
if DeltaTable.isDeltaTable(spark, ov_path):
    ov = (spark.read.format("delta").load(ov_path).where(F.col("valid_to") > F.current_timestamp())
          .select("category_code", "warehouse_code", "week_start", "override_qty").toPandas())
else:
    ov = pd.DataFrame(columns=["category_code", "warehouse_code", "week_start", "override_qty"])
print("current override rows:", len(ov))
res = apply_override(rows, ov)

out = pd.DataFrame({
    "forecast_date_key": res["date_key"].astype("int32"), "category_en": res["category_en"],
    "warehouse_key": res["warehouse_key"].astype("int64"), "horizon_day": res["horizon"].astype("int32"),
    "forecast_qty": res["forecast_qty"].astype(float), "forecast_lower": res["forecast_lower"].astype(float),
    "forecast_upper": res["forecast_upper"].astype(float), "override_qty": res["override_qty"].astype(float),
    "final_qty": res["final_qty"].astype(float), "model_version": version_label})
df = (spark.createDataFrame(out)
      .withColumn("scored_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_updated_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_run_id", F.lit(run_id)))
target = f"{ml_root}/Tables/dbo/pred_demand_forecast"
df.write.format("delta").mode("overwrite").save(target)  # table is created by nb_ddl_40_gold; schema must match
chk = spark.read.format("delta").load(target)
print(f"{run_id}: {chk.count()} rows, model demand_forecast/{latest.version}, last data day {last_origin:%Y-%m-%d}, "
      f"overridden {chk.where(F.col('override_qty').isNotNull()).count()}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
