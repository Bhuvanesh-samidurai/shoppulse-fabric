# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_carrier_rank (owner: DS, issue #94)
# A table, not a model: per Bundesland (dim_geography.region_code) x carrier, the observed share of late parcels
# and the average days late, each shrunk towards that carrier's overall value so small cells do not win by luck
# (shrinkage weight SHRINK_N parcels). Score = expected delay days x cost factor; there is no carrier cost source
# yet, so cost_eur_per_parcel stays null and the cost factor is 1 for every carrier (ranking by delay alone).
# Rank 1 per region = recommended. Overwrites lh_ml.rec_carrier.
# Same training rows as the late-delivery model: delivered orders inside the bulk of the replay window, purchased
# at least CENSOR_DAYS before the last delivery. The hold-out check ranks on the first 70% of those orders (by
# purchase time) and judges the choice on the last 30%: the recommended carrier's late rate there against the
# actual mix. No MLflow, no registered model. Gold source: lh_gold of this workspace; only in shoppulse-feat-*
# workspaces it falls back to shoppulse-data-test, anywhere else a missing fact_delivery raises an error.
import datetime as dt
import json
import traceback
import uuid

import numpy as np
import pandas as pd
import requests
from pyspark.sql import functions as F

GOLD_WORKSPACE_FALLBACK = "shoppulse-data-test"
POLICY_VERSION = "carrier_rank/1"
SHRINK_N = 20
CENSOR_DAYS = 30
BULK_FRACTION = 0.25
HOLDOUT_SHARE = 0.30
COST_FACTOR = {}  # carrier_key -> relative cost; empty = equal cost until a price list exists

ws_id = notebookutils.runtime.context["currentWorkspaceId"]


def onelake(ws, lakehouse):
    return f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lakehouse, ws)['id']}"


ml_root = onelake(ws_id, "lh_ml")
run_id = "mlcar-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
scored_at = dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_carrier_rank.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)


def workspace_id(name):
    token = notebookutils.credentials.getToken("pbi")
    items = requests.get("https://api.fabric.microsoft.com/v1/workspaces",
                         headers={"Authorization": f"Bearer {token}"}, timeout=60).json()["value"]
    return next(w["id"] for w in items if w["displayName"] == name)


gold_ws, gold_root = ws_id, onelake(ws_id, "lh_gold")
if not notebookutils.fs.exists(f"{gold_root}/Tables/dbo/fact_delivery"):  # feature workspaces: empty lh_gold
    ws_name = notebookutils.runtime.context["currentWorkspaceName"]
    if not ws_name.startswith("shoppulse-feat-"):  # never use another environment's data
        raise RuntimeError(f"lh_gold.dbo.fact_delivery is missing in {ws_name}; the Gold fallback is only "
                           "allowed in shoppulse-feat-* workspaces")
    gold_ws = workspace_id(GOLD_WORKSPACE_FALLBACK)
    gold_root = onelake(gold_ws, "lh_gold")
gold = lambda t: spark.read.format("delta").load(f"{gold_root}/Tables/dbo/{t}")
print("Gold source workspace:", gold_ws)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

geo = gold("dim_geography").select("geography_key", "region_code")
dates = gold("dim_date").select(F.col("date_key").alias("promised_date_key"), F.col("date").alias("promised_date"))
fd = (gold("fact_delivery").where(F.col("delivered_ts").isNotNull() & ((F.col("carrier_key") != -1)))
      .join(geo, F.col("ship_to_geography_key") == F.col("geography_key"), "left").join(dates, "promised_date_key", "left")
      .select("carrier_key", "region_code", "purchase_ts", "delivered_ts", "promised_date", "is_on_time").toPandas())
all_orders = gold("fact_delivery").select("purchase_ts").toPandas()
for c in ("purchase_ts", "delivered_ts", "promised_date"):
    fd[c] = pd.to_datetime(fd[c])
fd["region_code"] = fd["region_code"].fillna("unknown")
fd["late"] = (~fd["is_on_time"].astype(bool)).astype(int)
# days late = delivery after the end of the promised day, else 0
fd["delay_days"] = ((fd["delivered_ts"] - (fd["promised_date"] + pd.Timedelta(days=1))).dt.total_seconds() / 86400).clip(lower=0)

daily = pd.to_datetime(all_orders["purchase_ts"]).dt.normalize().value_counts()
bulk_start = daily[daily >= BULK_FRACTION * daily.quantile(0.9)].index.min()
cutoff = fd["delivered_ts"].max() - pd.Timedelta(days=CENSOR_DAYS)
print(f"delivered with carrier: {len(fd)}, bulk start {bulk_start}, cutoff {cutoff}, purchase range "
      f"{fd['purchase_ts'].min()} .. {fd['purchase_ts'].max()}")
data = fd[(fd["purchase_ts"] >= bulk_start) & (fd["purchase_ts"] <= cutoff)].sort_values("purchase_ts").reset_index(drop=True)
if data.empty:
    raise RuntimeError(f"no training rows: delivered with carrier {len(fd)}, bulk start {bulk_start}, cutoff {cutoff}, "
                       f"purchases {fd['purchase_ts'].min()} .. {fd['purchase_ts'].max()}")
print(f"{len(data)} delivered orders, purchases {data['purchase_ts'].min():%Y-%m-%d} .. {data['purchase_ts'].max():%Y-%m-%d}")


def rank_table(d):
    """Per region x carrier: shrunk late rate and delay days, score, rank, current share."""
    carrier_avg = d.groupby("carrier_key")[["late", "delay_days"]].mean().rename(columns=lambda c: f"avg_{c}")
    g = d.groupby(["region_code", "carrier_key"]).agg(n=("late", "size"), late=("late", "sum"), delay=("delay_days", "sum")).reset_index()
    g = g.join(carrier_avg, on="carrier_key")
    g["expected_late_rate"] = (g["late"] + SHRINK_N * g["avg_late"]) / (g["n"] + SHRINK_N)
    g["expected_delay_days"] = (g["delay"] + SHRINK_N * g["avg_delay_days"]) / (g["n"] + SHRINK_N)
    g["cost_factor"] = g["carrier_key"].map(COST_FACTOR).fillna(1.0)
    g["score"] = g["expected_delay_days"] * g["cost_factor"]
    g["current_share"] = g["n"] / g.groupby("region_code")["n"].transform("sum")
    g = g.sort_values(["region_code", "score", "n", "carrier_key"], ascending=[True, True, False, True])
    g["carrier_rank"] = g.groupby("region_code").cumcount() + 1
    g["is_recommended"] = g["carrier_rank"] == 1
    return g


# hold-out check: rank on the first 70%, judge on the last 30%
split = data["purchase_ts"].iloc[int(len(data) * (1 - HOLDOUT_SHARE))]
train, test = data[data["purchase_ts"] < split], data[data["purchase_ts"] >= split]
rec = rank_table(train).query("is_recommended")[["region_code", "carrier_key"]]
t = test.groupby(["region_code", "carrier_key"]).agg(n=("late", "size"), late=("late", "sum"), delay=("delay_days", "sum")).reset_index()
region_all = test.groupby("region_code").agg(n_all=("late", "size"), late_all=("late", "sum"), delay_all=("delay_days", "sum")).reset_index()
chk = rec.merge(t, on=["region_code", "carrier_key"], how="inner").merge(region_all, on="region_code")
chk = chk[chk["n"] >= 5]  # the recommended carrier needs some hold-out parcels in the region to be judged
w = chk["n_all"]  # weight regions by their hold-out parcels
holdout = {
    "train_to": str(split.date()), "test_orders": len(test), "regions_judged": len(chk),
    "regions_total": int(test["region_code"].nunique()), "test_orders_in_judged_regions": int(w.sum()),
    "current_late_rate": float(chk["late_all"].sum() / w.sum()),
    "recommended_late_rate": float((w * chk["late"] / chk["n"]).sum() / w.sum()),
    "current_delay_days": float(chk["delay_all"].sum() / w.sum()),
    "recommended_delay_days": float((w * chk["delay"] / chk["n"]).sum() / w.sum()),
}
print("hold-out:", json.dumps(holdout, indent=2))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

final = rank_table(data)
final["n_region"] = final.groupby("region_code")["n"].transform("sum")
best = final[final["is_recommended"]]
in_sample = {  # expected delay days per parcel, weighted by each region's parcels: today's mix vs everything on rank 1
    "current_expected_delay_days": float((final["current_share"] * final["expected_delay_days"] * final["n_region"]).sum() / len(data)),
    "recommended_expected_delay_days": float((best["expected_delay_days"] * best["n_region"]).sum() / len(data)),
}
out = pd.DataFrame({
    "region_code": final["region_code"], "carrier_key": final["carrier_key"].astype("int64"),
    "deliveries_observed": final["n"].astype("int32"), "expected_late_rate": final["expected_late_rate"].astype(float),
    "expected_delay_days": final["expected_delay_days"].astype(float), "cost_eur_per_parcel": np.nan,
    "score": final["score"].astype(float), "carrier_rank": final["carrier_rank"].astype("int32"),
    "is_recommended": final["is_recommended"], "current_share": final["current_share"].astype(float),
    "model_version": POLICY_VERSION})
df = (spark.createDataFrame(out)
      .withColumn("cost_eur_per_parcel", F.col("cost_eur_per_parcel").cast("double"))
      .withColumn("scored_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_updated_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_run_id", F.lit(run_id)))
df.write.format("delta").mode("overwrite").save(f"{ml_root}/Tables/dbo/rec_carrier")  # table created by nb_ddl_40_gold
res = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/rec_carrier")
summary = {"run_id": run_id, "rows": res.count(), "distinct_keys": res.select("region_code", "carrier_key").distinct().count(),
           "runs_in_table": res.select("_run_id").distinct().count(), "regions": int(final["region_code"].nunique()),
           "cells_with_30_plus": int((final["n"] >= 30).sum()), "cells": len(final), "holdout": holdout,
           "in_sample": in_sample, "shrink_n": SHRINK_N}
notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_carrier_rank_summary.json", json.dumps(summary, indent=2, default=str), True)
print(json.dumps(summary, indent=2, default=str))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
