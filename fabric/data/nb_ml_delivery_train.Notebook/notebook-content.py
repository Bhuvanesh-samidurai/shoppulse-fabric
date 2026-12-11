# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_delivery_train (owner: DS, issue #91)
# Two LightGBM classifiers, one per scoring stage, both tracked in MLflow and registered:
#   delivery_delay_purchase: what is known when the order is placed
#   delivery_delay_shipped:  purchase features + handling hours, pick-to-ship hours and carrier (known at handover)
# Time-split backtest: expanding window over purchase_ts, N_FOLDS folds, never random.
# Training rows: delivered orders only, inside the bulk of the replay window (the first weeks hold only orders
# that were already open, nearly all late) and at least CENSOR_DAYS before the last delivery (later orders
# could only appear as on time because the late ones are not delivered yet).
# Run nb_ml_delivery_features first.
import json
import tempfile
import traceback

import lightgbm as lgb
import mlflow
import numpy as np
import pandas as pd
from mlflow.tracking import MlflowClient
from pyspark.sql import functions as F
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
)

N_FOLDS = 4
CENSOR_DAYS = 30
BULK_FRACTION = 0.25  # bulk starts on the first day with >= 25% of the p90 daily order count
TARGET_AUC = 0.75
MIN_ROWS = 200  # minimum training rows per stage
MIN_LATE = 20   # minimum late rows per stage
EXPERIMENT = "shoppulse-delivery-delay"
PARAMS = {"objective": "binary", "learning_rate": 0.05, "n_estimators": 300, "num_leaves": 15,
          "min_child_samples": 30, "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8,
          "reg_lambda": 1.0, "random_state": 42, "verbose": -1}

CATEGORICAL = ["category_en", "region_code", "macro_region", "warehouse_key"]
PURCHASE = ["promised_days", "n_units", "n_lines", "n_sellers", "weight_g", "volume_cm3", "freight", "order_value",
            "dist_wh_km", "dist_seller_km", "weekday", "hour", "is_holiday", "is_peak", "wh_orders_48h",
            "seller_prior_n", "seller_late_rate"] + CATEGORICAL
SHIPPED = PURCHASE + ["handling_hours", "pick_to_ship_hours", "carrier_key"]
STAGES = {"purchase": ("delivery_delay_purchase", PURCHASE + [], CATEGORICAL),
          "shipped": ("delivery_delay_shipped", SHIPPED, CATEGORICAL + ["carrier_key"])}

ws_id = notebookutils.runtime.context["currentWorkspaceId"]
ml_root = f"abfss://{ws_id}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get('lh_ml')['id']}"


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_delivery_train.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)
mlflow.set_experiment(EXPERIMENT)
mlflow.lightgbm.autolog(disable=True)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

feats = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/ml_delivery_features")

daily = feats.groupBy(F.to_date("purchase_ts").alias("d")).count().toPandas().sort_values("d")
bulk_start = daily[daily["count"] >= BULK_FRACTION * daily["count"].quantile(0.9)]["d"].min()
last_delivery = feats.agg(F.max("delivered_ts")).first()[0]
cutoff = pd.Timestamp(last_delivery) - pd.Timedelta(days=CENSOR_DAYS)
pdf = (feats.where(F.col("late").isNotNull()).toPandas()
       .assign(purchase_ts=lambda d: pd.to_datetime(d["purchase_ts"])))
pdf = pdf[(pdf["purchase_ts"] >= pd.Timestamp(bulk_start)) & (pdf["purchase_ts"] <= cutoff)] \
    .sort_values("purchase_ts").reset_index(drop=True)


def check_training_data(df, name):
    """Fail clearly before fitting: too few rows, one class only, or too few late rows. Registers no model."""
    n = len(df)
    late = int(df["late"].astype(int).sum()) if n else 0
    on_time = n - late
    problems = []
    if n < MIN_ROWS:
        problems.append(f"rows {n} < {MIN_ROWS}")
    if on_time < 1:
        problems.append("no on-time rows (one class only)")
    if late < MIN_LATE:
        problems.append(f"late rows {late} < {MIN_LATE}")
    if problems:
        raise ValueError(f"insufficient training data: {name}: rows={n}, late={late}, on_time={on_time}; "
                         + "; ".join(problems))


check_training_data(pdf, "all stages")  # raises before the window is printed (empty frame has no min/max)
print(f"training window {pdf['purchase_ts'].min():%Y-%m-%d} .. {pdf['purchase_ts'].max():%Y-%m-%d}: "
      f"{len(pdf)} delivered orders, late share {pdf['late'].mean():.3%}")


def prepare(df, cols, cats, categories):
    X = df[cols].copy()
    for c in cats:
        X[c] = pd.Categorical(X[c].astype(str), categories=categories[c])
    return X


def fit(X, y):
    return lgb.LGBMClassifier(**PARAMS).fit(X, y)


def top_shap(model, X, k=10):
    contrib = model.booster_.predict(X, pred_contrib=True)[:, :-1]  # exact TreeSHAP values, last column = bias
    mean_abs = pd.Series(np.abs(contrib).mean(axis=0), index=X.columns).sort_values(ascending=False)
    return mean_abs.head(k)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

for stage in STAGES:  # check every stage first, so a failing stage cannot leave a half-registered pair
    check_training_data(pdf[pdf["carrier_known"].astype(bool)] if stage == "shipped" else pdf, stage)
summary = {}
client = MlflowClient()
for stage, (model_name, cols, cats) in STAGES.items():
    data = pdf
    if stage == "shipped":
        data = pdf[pdf["carrier_known"].astype(bool)].reset_index(drop=True)
    categories = {c: sorted(data[c].astype(str).unique().tolist()) for c in cats}
    y = data["late"].astype(int)
    X = prepare(data, cols, cats, categories)

    edges = np.linspace(0, len(data), N_FOLDS + 2).astype(int)  # N_FOLDS + 1 chunks in time order
    folds, oof = [], []
    with mlflow.start_run(run_name=f"{model_name}") as run:
        mlflow.log_params({**PARAMS, "stage": stage, "n_folds": N_FOLDS, "censor_days": CENSOR_DAYS,
                           "bulk_start": str(bulk_start), "train_rows": len(data), "n_features": len(cols),
                           "features": ",".join(cols)})
        for k in range(1, N_FOLDS + 1):
            tr, te = slice(0, edges[k]), slice(edges[k], edges[k + 1])
            m = fit(X.iloc[tr], y.iloc[tr])
            p = m.predict_proba(X.iloc[te])[:, 1]
            yt = y.iloc[te]
            res = {"fold": k, "train_rows": int(edges[k]), "test_rows": len(yt), "late_share": float(yt.mean()),
                   "test_from": str(data["purchase_ts"].iloc[edges[k]].date()),
                   "test_to": str(data["purchase_ts"].iloc[edges[k + 1] - 1].date()),
                   "auc": float(roc_auc_score(yt, p)), "pr_auc": float(average_precision_score(yt, p)),
                   "logloss": float(log_loss(yt, p, labels=[0, 1])), "brier": float(brier_score_loss(yt, p))}
            folds.append(res)
            oof.append(p)
            mlflow.log_metrics({f"fold{k}_{n}": res[n] for n in ("auc", "pr_auc", "logloss", "brier")})
        oof = np.concatenate(oof)
        mean_auc = float(np.mean([f["auc"] for f in folds]))
        mlflow.log_metrics({"mean_auc": mean_auc, "min_auc": float(min(f["auc"] for f in folds)),
                            "mean_pr_auc": float(np.mean([f["pr_auc"] for f in folds])),
                            "meets_target": float(mean_auc >= TARGET_AUC)})

        final = fit(X, y)
        shap_top = top_shap(final, X)
        meta = {"stage": stage, "features": cols, "categorical": cats, "categories": categories,
                # risk bands from out-of-fold scores: top 5% = high, next 15% = medium
                "bands": {"medium": float(np.quantile(oof, 0.80)), "high": float(np.quantile(oof, 0.95))},
                "shap_mean_abs": shap_top.round(5).to_dict(), "folds": folds, "mean_auc": mean_auc}
        with tempfile.TemporaryDirectory() as tmp:
            for name, obj in (("meta.json", meta), ("folds.json", folds)):
                path = f"{tmp}/{name}"
                with open(path, "w") as fh:
                    json.dump(obj, fh, indent=2)
                mlflow.log_artifact(path)
        mlflow.set_tags({"shap_top3": ", ".join(shap_top.index[:3]), "stage": stage})
        mlflow.lightgbm.log_model(final.booster_, "model", registered_model_name=model_name)
        version = max(int(v.version) for v in client.search_model_versions(f"name='{model_name}'"))
        summary[stage] = {"run_id": run.info.run_id, "model": f"{model_name}/{version}", "mean_auc": mean_auc,
                          "folds": folds, "shap": shap_top.round(4).to_dict(), "bands": meta["bands"]}

notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_delivery_train_summary.json",
                     json.dumps(summary, indent=2, default=str), True)  # runs, folds, SHAP, bands for the model card
print(json.dumps(summary, indent=2, default=str))
for stage, s in summary.items():
    print(f"{stage}: mean AUC {s['mean_auc']:.3f} (target {TARGET_AUC}) -> {'OK' if s['mean_auc'] >= TARGET_AUC else 'BELOW TARGET'}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
