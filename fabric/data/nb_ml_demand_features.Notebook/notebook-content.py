# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_demand_features (owner: DS, issue #92)
# Gold -> daily units per category x warehouse -> one row per (series, origin day, horizon 1..28) for a direct
# multi-horizon model, written to lh_ml.ml_demand_features (internal table, full overwrite).
# Every feature of a row uses only days <= origin_date. The target day contributes calendar facts only
# (weekday, German holiday, Black Friday week, Q4) and past same-weekday values at least one week before it.
# Rows whose target day is after the last data day have y = null: the newest origin is the scoring set.
# The series window is the bulk of the replay data: it starts on the first day with >= BULK_FRACTION of the p90
# daily volume and ends on the last such day (the first and last days of a replay are partial).
# Gold source: lh_gold of this workspace; only in shoppulse-feat-* workspaces (no Gold data) it falls back to
# GOLD_WORKSPACE_FALLBACK. Anywhere else a missing fact_order_line raises an error. Run before train and score.
import traceback

import numpy as np
import pandas as pd
import requests
from pyspark.sql import functions as F

GOLD_WORKSPACE_FALLBACK = "shoppulse-data-test"
HORIZON = 28
BULK_FRACTION = 0.25

ws_id = notebookutils.runtime.context["currentWorkspaceId"]


def onelake(ws, lakehouse):
    return f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lakehouse, ws)['id']}"


ml_root = onelake(ws_id, "lh_ml")


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_demand_features.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)


def workspace_id(name):
    token = notebookutils.credentials.getToken("pbi")
    items = requests.get("https://api.fabric.microsoft.com/v1/workspaces",
                         headers={"Authorization": f"Bearer {token}"}, timeout=60).json()["value"]
    return next(w["id"] for w in items if w["displayName"] == name)


gold_ws, gold_root = ws_id, onelake(ws_id, "lh_gold")
if not notebookutils.fs.exists(f"{gold_root}/Tables/dbo/fact_order_line"):  # feature workspaces: empty lh_gold
    ws_name = notebookutils.runtime.context["currentWorkspaceName"]
    if not ws_name.startswith("shoppulse-feat-"):  # never train on another environment's data
        raise RuntimeError(f"lh_gold.dbo.fact_order_line is missing in {ws_name}; the Gold fallback is only "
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

prod = gold("dim_product").select("product_key", "category_en")
wh = gold("dim_warehouse").where(F.col("warehouse_key") > 0).select("warehouse_key", "warehouse_code").toPandas()
daily = (gold("fact_order_line").where(F.col("order_date_key") > 0).join(prod, "product_key", "left")
         .groupBy("order_date_key", F.coalesce("category_en", F.lit("unknown")).alias("category_en"), "warehouse_key")
         .agg(F.sum("quantity").alias("units")).toPandas())
daily["date"] = pd.to_datetime(daily["order_date_key"].astype(str), format="%Y%m%d")
cal = (gold("dim_date").where(F.col("date_key") > 0)
       .select("date", "is_holiday_de", "is_black_friday_week", "is_q4_peak").toPandas())
cal["date"] = pd.to_datetime(cal["date"])
cal = cal.set_index("date")

total = daily.groupby("date")["units"].sum()
busy = total[total >= BULK_FRACTION * total.quantile(0.9)].index
start, end = busy.min(), busy.max()
daily = daily[(daily["date"] >= start) & (daily["date"] <= end)]
days = pd.date_range(start, end)
print(f"series window {start:%Y-%m-%d} .. {end:%Y-%m-%d} ({len(days)} days), {int(daily['units'].sum())} units")

wide = (daily.pivot_table(index="date", columns=["category_en", "warehouse_key"], values="units", aggfunc="sum")
        .reindex(days).fillna(0.0))
series = list(wide.columns)  # (category_en, warehouse_key)
U = wide.to_numpy()
n_days, n_series = U.shape
cat_of = np.array([c for c, _ in series])
wh_of = np.array([w for _, w in series])


def roll(a, k):
    return pd.DataFrame(a).rolling(k, min_periods=1).mean().to_numpy()


m7, m14, m28 = roll(U, 7), roll(U, 14), roll(U, 28)
# category and warehouse level volume (all series of the category / warehouse), 28-day mean per day
cat_series = {c: roll(U[:, cat_of == c].sum(axis=1, keepdims=True), 28)[:, 0] for c in set(cat_of)}
wh_series = {w: roll(U[:, wh_of == w].sum(axis=1, keepdims=True), 28)[:, 0] for w in set(wh_of)}
cat_m28 = np.column_stack([cat_series[c] for c in cat_of])
wh_m28 = np.column_stack([wh_series[w] for w in wh_of])

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

MIN_HIST = 7  # first origin = day 7 of the window
origins = np.arange(MIN_HIST - 1, n_days)
blocks = []
for h in range(1, HORIZON + 1):
    t_idx = origins + h
    t_dates = start + pd.to_timedelta(t_idx, unit="D")
    y = np.where((t_idx < n_days)[:, None], U[np.minimum(t_idx, n_days - 1)], np.nan)
    k0 = -(-h // 7)  # ceil(h / 7): first lag in weeks that is not after the origin
    lags = np.stack([np.where((t_idx - 7 * (k0 + j) >= 0)[:, None], U[np.maximum(t_idx - 7 * (k0 + j), 0)], np.nan)
                     for j in range(4)])  # same weekday, k0..k0+3 weeks back; nan before the window starts
    snaive = lags[0]
    dow_mean4 = np.nanmean(lags, axis=0)
    flags = cal.reindex(t_dates)
    block = pd.DataFrame({
        "category_en": np.tile(cat_of, len(origins)),
        "warehouse_key": np.tile(wh_of, len(origins)).astype("int64"),
        "origin_date": np.repeat(start + pd.to_timedelta(origins, unit="D"), n_series),
        "target_date": np.repeat(t_dates, n_series),
        "horizon": h,
        "y": y.reshape(-1),
        "m7": m7[origins].reshape(-1), "m14": m14[origins].reshape(-1), "m28": m28[origins].reshape(-1),
        "cat_m28": cat_m28[origins].reshape(-1), "wh_m28": wh_m28[origins].reshape(-1),
        "snaive": snaive.reshape(-1), "dow_mean4": dow_mean4.reshape(-1),
        "dow": np.repeat(t_dates.dayofweek.to_numpy(), n_series),
        "is_holiday": np.repeat(flags["is_holiday_de"].fillna(False).astype(int).to_numpy(), n_series),
        "is_black_friday_week": np.repeat(flags["is_black_friday_week"].fillna(False).astype(int).to_numpy(), n_series),
        "is_q4_peak": np.repeat(flags["is_q4_peak"].fillna(False).astype(int).to_numpy(), n_series),
    })
    blocks.append(block)

feat = pd.concat(blocks, ignore_index=True).merge(wh, on="warehouse_key", how="left")
# Level-free ratios against the series' own 28-day level: the model learns multiplicative corrections only
feat["base"] = feat["m28"] + 0.05
for name, col in (("r7", "m7"), ("r14", "m14"), ("rsn", "snaive"), ("rdow", "dow_mean4")):
    feat[name] = feat[col] / feat["base"]
feat["date_key"] = feat["target_date"].dt.strftime("%Y%m%d").astype(int)
out = spark.createDataFrame(feat).withColumn("_features_at", F.current_timestamp())
out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(f"{ml_root}/Tables/dbo/ml_demand_features")
print("feature rows:", len(feat), "series:", n_series, "last origin:", feat["origin_date"].max().date(),
      "labelled:", int(feat["y"].notna().sum()))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
