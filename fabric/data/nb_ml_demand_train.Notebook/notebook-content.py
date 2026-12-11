# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_demand_train (owner: DS, issue #92)
# Global LightGBM (Poisson) for daily units per category x warehouse, direct forecast for horizon 1..28.
# Rolling-origin backtest, 3 folds: fold origin = last data day minus an offset; a fold trains only on rows
# whose target day is <= the origin and is tested on the 28 days after it (cut at the last data day).
# Baselines: seasonal naive (same weekday of the last full week before the origin) and flat level (28-day mean).
# Offsets: 28/21/14 days while the history is short (< LONG_HISTORY_DAYS); 84/56/28 once the full history is
# loaded, so every fold tests close to the full 28-day horizon. Run nb_ml_demand_features first.
import json
import tempfile
import traceback

import lightgbm as lgb
import mlflow
import numpy as np
import pandas as pd
from mlflow.tracking import MlflowClient
from scipy.stats import poisson

LONG_HISTORY_DAYS = 150
EXPERIMENT = "shoppulse-demand-forecast-v2"  # v2: the old name is stuck in Fabric (PERMISSION_DENIED, cannot be recreated)
TARGET_MAPE = 0.20
MIN_ROWS = 500  # minimum labelled rows overall and per fold's training set
PARAMS = {"objective": "poisson", "learning_rate": 0.05, "n_estimators": 250, "num_leaves": 15,
          "min_child_samples": 100, "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8,
          "reg_lambda": 5.0, "random_state": 42, "verbose": -1}
CATEGORICAL = ["category_en", "warehouse_key"]
FEATURES = ["horizon", "dow", "is_holiday", "is_black_friday_week", "is_q4_peak", "m7", "m14", "m28", "cat_m28",
            "wh_m28", "snaive", "dow_mean4"] + CATEGORICAL

ws_id = notebookutils.runtime.context["currentWorkspaceId"]
ml_root = f"abfss://{ws_id}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get('lh_ml')['id']}"


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_demand_train.txt",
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

df = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/ml_demand_features").toPandas()
last_day = df["origin_date"].max()  # newest origin = last data day (scoring set, y is null)
first_day = df["origin_date"].min()
history = (last_day - first_day).days + 1 + 6
offsets = [84, 56, 28] if history >= LONG_HISTORY_DAYS else [28, 21, 14]
labelled = df[df["y"].notna()]
categories = {c: sorted(df[c].astype(str).unique().tolist()) for c in CATEGORICAL}
print(f"history ~{history} days, last day {last_day}, fold offsets {offsets}, labelled rows {len(labelled)}")


def check_training_data(labelled, last_day, offsets):
    """Fail clearly before fitting: too few rows, no demand, or a backtest fold with an empty train or test set."""
    n = len(labelled)
    problems = []
    if n < MIN_ROWS:
        problems.append(f"rows {n} < {MIN_ROWS}")
    if n == 0 or float(labelled["y"].sum()) <= 0:
        problems.append("no positive demand in the target")
    if n:
        for off in offsets:
            origin = last_day - pd.Timedelta(days=off)
            n_tr = int((labelled["target_date"] <= origin).sum())
            n_te = int((labelled["origin_date"] == origin).sum())
            if n_tr < MIN_ROWS or n_te == 0:
                problems.append(f"fold offset {off}d: train rows {n_tr} (min {MIN_ROWS}), test rows {n_te}")
    if problems:
        raise ValueError(f"insufficient training data: demand_forecast: rows={n}; " + "; ".join(problems))


check_training_data(labelled, last_day, offsets)


def prepare(d):
    X = d[FEATURES].copy()
    for c in CATEGORICAL:
        X[c] = pd.Categorical(X[c].astype(str), categories=categories[c])
    return X


def fit(d):
    return lgb.LGBMRegressor(**PARAMS).fit(prepare(d), d["y"])


def mape(y, p):
    m = y > 0
    return float(np.mean(np.abs(y[m] - p[m]) / y[m])) if m.any() else float("nan")


def wape(y, p):
    return float(np.abs(y - p).sum() / max(y.sum(), 1e-9))


def metrics(t, col):
    """Daily and weekly (7-day buckets per series) error of prediction column col; MAPE only on buckets with demand."""
    t = t.assign(week=(t["horizon"] - 1) // 7)
    wk = t.groupby(["category_en", "warehouse_key", "week"])[["y", col]].sum()
    tot = t.groupby("target_date")[["y", col]].sum()
    return {"mape_daily": mape(t["y"].to_numpy(), t[col].to_numpy()), "wape_daily": wape(t["y"], t[col]),
            "mape_weekly": mape(wk["y"].to_numpy(), wk[col].to_numpy()), "wape_weekly": wape(wk["y"], wk[col]),
            "mape_total_daily": mape(tot["y"].to_numpy(), tot[col].to_numpy())}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

folds, tests = [], []
with mlflow.start_run(run_name="demand_forecast") as run:
    mlflow.log_params({**PARAMS, "fold_offsets": str(offsets), "horizon": 28, "n_series": int(df.groupby(CATEGORICAL).ngroups),
                       "features": ",".join(FEATURES), "last_day": str(last_day.date()),
                       "first_day": str(first_day.date()), "train_rows": len(labelled)})
    for k, off in enumerate(offsets, start=1):
        origin = last_day - pd.Timedelta(days=off)
        train = labelled[labelled["target_date"] <= origin]
        test = labelled[labelled["origin_date"] == origin].copy()
        model = fit(train)
        test["model"] = np.clip(model.predict(prepare(test)), 0, None)
        test["flat"] = test["m28"]
        res = {"fold": k, "origin": str(origin.date()), "train_rows": len(train), "test_rows": len(test),
               "max_horizon": int(test["horizon"].max())}
        for name, col in (("model", "model"), ("snaive", "snaive"), ("flat", "flat")):
            for mname, v in metrics(test, col).items():
                res[f"{name}_{mname}"] = v
        folds.append(res)
        tests.append(test.assign(fold=k))
        mlflow.log_metrics({f"fold{k}_{n}": v for n, v in res.items() if n.split("_")[0] in ("model", "snaive", "flat")
                            and not np.isnan(v)})
    pooled = pd.concat(tests)
    for name in ("model", "snaive", "flat"):
        mlflow.log_metrics({f"pooled_{name}_{m}": v for m, v in metrics(pooled, name).items() if not np.isnan(v)})
    mean = {k: float(np.nanmean([f[k] for f in folds])) for k in folds[0] if k.split("_")[0] in ("model", "snaive", "flat")}
    mlflow.log_metrics({f"mean_{k}": v for k, v in mean.items() if not np.isnan(v)})
    mlflow.log_metrics({"meets_target_weekly": float(mean["model_mape_weekly"] <= TARGET_MAPE),
                        "beats_snaive_weekly": float(mean["model_mape_weekly"] < mean["snaive_mape_weekly"])})

    # Champion: LightGBM is scored only if it beats the flat 28-day level on weekly MAPE and WAPE; otherwise the
    # flat level is the forecast (a model that cannot beat a 28-day mean should not ship). Re-decided every run,
    # so LightGBM takes over by itself once the full history is loaded.
    champion = ("lightgbm" if mean["model_mape_weekly"] < mean["flat_mape_weekly"]
                and mean["model_wape_weekly"] < mean["flat_wape_weekly"] else "flat28")
    champ_col = "model" if champion == "lightgbm" else "flat"
    mlflow.log_metric("champion_is_lightgbm", float(champion == "lightgbm"))

    # 80% interval check on the champion: Poisson 10th/90th percentile around the forecast
    lo, hi = poisson.ppf(0.1, pooled[champ_col].clip(lower=1e-6)), poisson.ppf(0.9, pooled[champ_col].clip(lower=1e-6))
    coverage = float(((pooled["y"] >= lo) & (pooled["y"] <= hi)).mean())
    mlflow.log_metric("interval80_coverage", coverage)

    final = fit(labelled)
    X = prepare(labelled)
    contrib = final.booster_.predict(X, pred_contrib=True)[:, :-1]  # exact TreeSHAP values
    shap_top = pd.Series(np.abs(contrib).mean(axis=0), index=X.columns).sort_values(ascending=False).head(10)
    meta = {"features": FEATURES, "categorical": CATEGORICAL, "categories": categories, "folds": folds,
            "mean": mean, "champion": champion, "last_day": str(last_day.date()), "shap_mean_abs": shap_top.round(5).to_dict()}
    with tempfile.TemporaryDirectory() as tmp:
        path = f"{tmp}/meta.json"
        with open(path, "w") as fh:
            json.dump(meta, fh, indent=2, default=str)
        mlflow.log_artifact(path)
    mlflow.set_tags({"shap_top3": ", ".join(shap_top.index[:3]), "champion": champion})
    mlflow.lightgbm.log_model(final.booster_, "model", registered_model_name="demand_forecast")
    version = max(int(v.version) for v in MlflowClient().search_model_versions("name='demand_forecast'"))
    summary = {"run_id": run.info.run_id, "model": f"demand_forecast/{version}", "mean": mean, "folds": folds, "champion": champion,
               "shap": shap_top.round(4).to_dict(), "interval80_coverage": coverage, "fold_offsets": offsets}

notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_demand_train_summary.json",
                     json.dumps(summary, indent=2, default=str), True)  # runs, folds, SHAP for the model card
print(json.dumps(summary, indent=2, default=str))
print(f"weekly MAPE: model {mean['model_mape_weekly']:.3f}, seasonal naive {mean['snaive_mape_weekly']:.3f}, "
      f"flat {mean['flat_mape_weekly']:.3f}; target {TARGET_MAPE}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
