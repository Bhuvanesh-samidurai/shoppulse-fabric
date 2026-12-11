# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_reorder_run (owner: DS, issue #93)
# 1. Hold-out simulation: replay the last HOLDOUT_DAYS of real demand per warehouse x product, once with the
#    current baseline policy (s=1, S=6, the generator's (s, S) policy) and once per service level with the
#    recommended policy computed only from data before the hold-out. No emergency receipts: unmet demand is lost
#    and counted as a stock-out. Orders arrive after 1 to 3 days (same random lead times for every policy).
#    The service level that is used is the highest one whose average stock does not exceed the baseline's
#    ("fewer stock-outs at similar stock level").
# 2. rec_reorder: reorder point, safety stock and order-up-to level per warehouse x product from today's balance,
#    the category x warehouse forecast (pred_demand_forecast.final_qty, so write-back overrides flow in) split by
#    product share, the forecast error and the lead time. A wb_reorder_policy row replaces the computed levels.
#
# Method per pair: demand rate lam = forecast level per day x product share; sigma^2 = phi_p * lam, where
# phi_p = 1 + share * (phi - 1) and phi is the error dispersion of the 28-day-mean forecast on the category x
# warehouse series (sum of squared errors / sum of forecasts); lead time L = 2 days (mean of 1 to 3, variance 2/3,
# an assumption until Gold holds observed lead times); reorder point = service-level quantile of lead-time demand
# (negative binomial, mean lam * L, variance L * phi_p * lam + lam^2 * varL; Poisson without extra variance);
# safety stock = reorder point - round(lam * L); order-up-to = reorder point + max(1, ceil(lam * 7)).
# Overwrites lh_ml.rec_reorder. Run after nb_ml_demand_score. Gold source: lh_gold of this workspace; only in
# shoppulse-feat-* workspaces (no Gold data) it falls back to shoppulse-data-test, anywhere else it raises.
import datetime as dt
import hashlib
import json
import traceback
import uuid

import mlflow
import numpy as np
import pandas as pd
import requests
from delta.tables import DeltaTable
from pyspark.sql import functions as F
from scipy.stats import nbinom, poisson

GOLD_WORKSPACE_FALLBACK = "shoppulse-data-test"
POLICY_VERSION = "reorder_policy/1"
HOLDOUT_DAYS = 21
BULK_FRACTION = 0.25
SERVICE_GRID = [0.80, 0.90, 0.95, 0.98, 0.99, 0.995, 0.999, 0.9999]
SEEDS = 10
STOCK_TOLERANCE = 1.01  # "similar stock level": at most 1% more average stock than the baseline
LEAD_DAYS, LEAD_VAR = 2.0, 2.0 / 3.0  # uniform 1..3 days
CYCLE_DAYS = 7
SHARE_PRIOR = 0.5  # pseudo units per product when splitting a category level by product share
BASE_S_LOW, BASE_S_UP = 1, 6  # baseline (s, S) from generator/stock.py

ws_id = notebookutils.runtime.context["currentWorkspaceId"]


def onelake(ws, lakehouse):
    return f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lakehouse, ws)['id']}"


ml_root, bronze_root = onelake(ws_id, "lh_ml"), onelake(ws_id, "lh_bronze")
run_id = "mlro-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
scored_at = dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_reorder_run.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)


def workspace_id(name):
    token = notebookutils.credentials.getToken("pbi")
    items = requests.get("https://api.fabric.microsoft.com/v1/workspaces",
                         headers={"Authorization": f"Bearer {token}"}, timeout=60).json()["value"]
    return next(w["id"] for w in items if w["displayName"] == name)


gold_ws, gold_root = ws_id, onelake(ws_id, "lh_gold")
if not notebookutils.fs.exists(f"{gold_root}/Tables/dbo/fact_stock_snapshot"):  # feature workspaces: empty lh_gold
    ws_name = notebookutils.runtime.context["currentWorkspaceName"]
    if not ws_name.startswith("shoppulse-feat-"):  # never use another environment's data
        raise RuntimeError(f"lh_gold.dbo.fact_stock_snapshot is missing in {ws_name}; the Gold fallback is only "
                           "allowed in shoppulse-feat-* workspaces")
    gold_ws = workspace_id(GOLD_WORKSPACE_FALLBACK)
    gold_root = onelake(gold_ws, "lh_gold")
gold = lambda t: spark.read.format("delta").load(f"{gold_root}/Tables/dbo/{t}")
print("Gold source workspace:", gold_ws)
mlflow.set_experiment("shoppulse-reorder")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Every frame is sorted on its keys in Spark: toPandas() order is not stable between runs, and the seeded
# lead-time matrix is indexed by row position (issue #133).
dimp = (gold("dim_product").select("product_key", "product_id", "category_en", "is_current")
        .orderBy("product_id", "product_key").toPandas())
cur = dimp[dimp["is_current"].astype(bool)].drop_duplicates("product_id")[["product_id", "product_key", "category_en"]]
dimw = (gold("dim_warehouse").where(F.col("warehouse_key") > 0).select("warehouse_key", "warehouse_code")
        .orderBy("warehouse_key").toPandas())

snap = (gold("fact_stock_snapshot").where(F.col("snapshot_date_key") > 0)
        .select("snapshot_date_key", "warehouse_key", "product_key", "on_hand_qty")
        .orderBy("snapshot_date_key", "warehouse_key", "product_key", "on_hand_qty").toPandas()
        .merge(dimp[["product_key", "product_id"]], on="product_key").merge(cur[["product_id", "category_en"]], on="product_id"))
snap["date"] = pd.to_datetime(snap["snapshot_date_key"].astype(str), format="%Y%m%d")

dem = (gold("fact_order_line").where(F.col("order_date_key") > 0)
       .select("order_date_key", "warehouse_key", "product_key", "quantity")
       .orderBy("order_date_key", "warehouse_key", "product_key", "quantity").toPandas()
       .merge(dimp[["product_key", "product_id"]], on="product_key").merge(cur[["product_id", "category_en"]], on="product_id"))
dem["date"] = pd.to_datetime(dem["order_date_key"].astype(str), format="%Y%m%d")
dem = dem.groupby(["date", "warehouse_key", "category_en", "product_id"], as_index=False)["quantity"].sum() \
    .rename(columns={"quantity": "units"})

total = dem.groupby("date")["units"].sum()
busy = total[total >= BULK_FRACTION * total.quantile(0.9)].index
start, end = busy.min(), busy.max()  # bulk of the replay window, as in nb_ml_demand_features
dem = dem[(dem["date"] >= start) & (dem["date"] <= end)]
print(f"demand window {start:%Y-%m-%d} .. {end:%Y-%m-%d}, {int(dem['units'].sum())} units, "
      f"{snap.groupby(['warehouse_key', 'product_id']).ngroups} stocked pairs")


def balances(upto):
    """On-hand per warehouse x product on the last snapshot day <= upto (carried forward)."""
    # stable sort with full tie-break: several rows per pair and day must not pick a different "last" per run
    s = snap[snap["date"] <= upto].sort_values(["date", "product_key", "on_hand_qty"], kind="stable")
    return (s.groupby(["warehouse_key", "product_id"]).agg(on_hand=("on_hand_qty", "last"),
                                                         category_en=("category_en", "last"))
            .reset_index().sort_values(["warehouse_key", "product_id"]).reset_index(drop=True))


def dispersion(upto):
    """phi: sum of squared errors / sum of forecasts of the 28-day-mean forecast on category x warehouse days."""
    d = dem[dem["date"] <= upto].groupby(["date", "warehouse_key", "category_en"])["units"].sum().unstack([1, 2])
    d = d.reindex(pd.date_range(start, upto)).fillna(0.0)
    m = d.shift(1).rolling(28, min_periods=7).mean()
    ok = m.notna()
    return float(max(1.0, ((d - m) ** 2)[ok].sum().sum() / max(m[ok].sum().sum(), 1e-9)))


def plan(pairs, upto, phi, level=None):
    """lam per pair: category x warehouse level per day x product share (history up to `upto`)."""
    hist = dem[dem["date"] <= upto]
    days = min(28, (upto - start).days + 1)
    if level is None:  # flat level: last 28 days of the history
        recent = hist[hist["date"] > upto - pd.Timedelta(days=28)]
        level = recent.groupby(["warehouse_key", "category_en"])["units"].sum() / days
    level = level.rename("level").reset_index()
    u_p = hist.groupby(["warehouse_key", "product_id"])["units"].sum().rename("u_p").reset_index()
    u_c = hist.groupby(["warehouse_key", "category_en"])["units"].sum().rename("u_c").reset_index()
    n_c = pairs.groupby(["warehouse_key", "category_en"]).size().rename("n_c").reset_index()
    p = (pairs.merge(level, on=["warehouse_key", "category_en"], how="left").merge(u_p, on=["warehouse_key", "product_id"], how="left")
         .merge(u_c, on=["warehouse_key", "category_en"], how="left").merge(n_c, on=["warehouse_key", "category_en"], how="left"))
    p[["level", "u_p", "u_c"]] = p[["level", "u_p", "u_c"]].fillna(0.0)
    p["share"] = (p["u_p"] + SHARE_PRIOR) / (p["u_c"] + SHARE_PRIOR * p["n_c"])
    p["lam"] = p["level"] * p["share"]
    p["phi_p"] = 1.0 + p["share"] * (phi - 1.0)
    return p


def levels(p, service):
    """Reorder point = `service` quantile of lead-time demand. Demand is a few units a month per pair, so a normal
    approximation rounds nearly everything to 0; use a negative binomial (Poisson when there is no extra variance)
    with mean lam * L and variance L * phi_p * lam + lam^2 * varL."""
    lam, phi_p = p["lam"].to_numpy(), p["phi_p"].to_numpy()
    mu = lam * LEAD_DAYS
    var = LEAD_DAYS * phi_p * lam + lam**2 * LEAD_VAR
    over = var > mu * (1 + 1e-9)
    rop = np.zeros(len(lam), dtype=int)
    pois = (~over) & (mu > 0)
    rop[pois] = poisson.ppf(service, mu[pois]).astype(int)
    n = mu[over] ** 2 / (var[over] - mu[over])
    rop[over] = nbinom.ppf(service, n, mu[over] / var[over]).astype(int)
    ss = np.maximum(rop - np.round(mu).astype(int), 0)  # buffer above the expected lead-time demand
    smax = rop + np.maximum(1, np.ceil(lam * CYCLE_DAYS)).astype(int)
    return ss, rop, smax

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def simulate(on_hand, s, S, D, lead):
    """(s, S) replay without emergency receipts. D: pairs x days demand, lead: pairs x orders lead days."""
    n, days = D.shape
    oh = on_hand.astype(float).copy()
    arrive, qty, k = np.full(n, -1), np.zeros(n), np.zeros(n, dtype=int)
    stock_days, short_units, so_days = 0.0, 0.0, 0
    short_pairs = np.zeros(n, dtype=bool)

    def reorder(t):
        trig = (oh <= s) & (arrive < 0) & (S > oh)
        idx = np.where(trig)[0]
        arrive[idx] = t + lead[idx, np.minimum(k[idx], lead.shape[1] - 1)]
        qty[idx] = S[idx] - oh[idx]
        k[idx] += 1

    reorder(-1)
    for t in range(days):
        got = arrive == t
        oh[got] += qty[got]
        arrive[got] = -1
        sold = np.minimum(oh, D[:, t])
        short = D[:, t] - sold
        oh -= sold
        short_units += short.sum()
        so_days += int((short > 0).sum())
        short_pairs |= short > 0
        stock_days += oh.sum()
        reorder(t)
    demand = float(D.sum())
    return {"demand_units": demand, "short_units": float(short_units), "fill_rate": 1 - short_units / max(demand, 1e-9),
            "stockout_pair_days": so_days, "stockout_pairs": int(short_pairs.sum()),
            "avg_on_hand_per_pair": stock_days / (days * n), "avg_total_stock": stock_days / days}


origin = end - pd.Timedelta(days=HOLDOUT_DAYS)
pairs0 = balances(origin).reset_index(drop=True)
phi0 = dispersion(origin)
p0 = plan(pairs0, origin, phi0)
idx = pd.MultiIndex.from_frame(pairs0[["warehouse_key", "product_id"]])
hold = dem[dem["date"] > origin].copy()
hold["pair"] = idx.get_indexer(pd.MultiIndex.from_frame(hold[["warehouse_key", "product_id"]]))
hold = hold[hold["pair"] >= 0]
D = np.zeros((len(pairs0), HOLDOUT_DAYS))
np.add.at(D, (hold["pair"].to_numpy(), (hold["date"] - origin).dt.days.to_numpy() - 1), hold["units"].to_numpy())
oh0 = pairs0["on_hand"].clip(lower=0).to_numpy()
policies = {"baseline": (np.full(len(oh0), BASE_S_LOW), np.full(len(oh0), BASE_S_UP, dtype=float))}
for service in SERVICE_GRID:
    _, rop, smax = levels(p0, service)
    policies[f"service_{service}"] = (rop, smax.astype(float))
# SEEDS random lead-time draws (1 to 3 days, the same draws for every policy); report the mean over the draws
runs = {name: [] for name in policies}
for seed in range(SEEDS):
    lead = np.random.default_rng(seed).integers(1, 4, size=(len(pairs0), HOLDOUT_DAYS))
    for name, (s_arr, S_arr) in policies.items():
        runs[name].append(simulate(oh0, s_arr, S_arr, D, lead))
sim = {name: {k: float(np.mean([r[k] for r in rs])) for k in rs[0]} for name, rs in runs.items()}
wins = {name: float(np.mean([r["short_units"] < b["short_units"] for r, b in zip(rs, runs["baseline"], strict=True)]))
        for name, rs in runs.items() if name != "baseline"}  # share of draws with fewer stocked-out units than baseline
base_stock = sim["baseline"]["avg_on_hand_per_pair"]
ok = [s for s in SERVICE_GRID if sim[f"service_{s}"]["avg_on_hand_per_pair"] <= base_stock * STOCK_TOLERANCE]
chosen = max(ok) if ok else min(SERVICE_GRID)
print(f"hold-out {origin + pd.Timedelta(days=1):%Y-%m-%d} .. {end:%Y-%m-%d}, {len(pairs0)} pairs, phi {phi0:.2f}")
for name, r in sim.items():
    print(name, {k: round(v, 4) for k, v in r.items()})
print("chosen service level:", chosen, "- share of lead-time draws with fewer short units than baseline:",
      wins[f"service_{chosen}"])

with mlflow.start_run(run_name="reorder_simulation"):
    mlflow.log_params({"holdout_days": HOLDOUT_DAYS, "lead_days": LEAD_DAYS, "cycle_days": CYCLE_DAYS,
                       "phi": round(float(phi0), 4), "baseline_reorder_point": BASE_S_LOW, "baseline_order_up_to": BASE_S_UP,
                       "service_level": float(chosen), "policy_version": POLICY_VERSION, "pairs": len(pairs0)})
    for name, r in sim.items():  # plain names and finite floats only; the MLflow endpoint rejected dotted keys
        mlflow.log_metrics({f"{name.replace('.', 'p')}_{k}": float(v) for k, v in r.items() if np.isfinite(v)})
    mlflow.log_metrics({"fewer_stockouts_than_baseline": float(sim[f"service_{chosen}"]["short_units"] < sim["baseline"]["short_units"]),
                        "win_share_over_draws": wins[f"service_{chosen}"]})
    sim_run = mlflow.active_run().info.run_id

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# rec_reorder from today's balances
as_of = snap["date"].max()
pairs = balances(as_of)
phi = dispersion(end)
fc_path = f"{ml_root}/Tables/dbo/pred_demand_forecast"
if not DeltaTable.isDeltaTable(spark, fc_path):
    raise RuntimeError("lh_ml.pred_demand_forecast is missing; run nb_ml_demand_score first")
fc = spark.read.format("delta").load(fc_path)
level = (fc.groupBy("warehouse_key", "category_en").agg(F.avg("final_qty").alias("level")).toPandas()
         .set_index(["warehouse_key", "category_en"])["level"])
p = plan(pairs, end, phi, level=level)
ss, rop, smax = levels(p, chosen)
p["safety_stock"], p["reorder_point"], p["max_stock"] = ss, rop, smax
p["policy_source"] = "model"

pol_path = f"{bronze_root}/Tables/dbo/wb_reorder_policy"
if DeltaTable.isDeltaTable(spark, pol_path):
    pol = (spark.read.format("delta").load(pol_path).where(F.col("valid_to") > F.current_timestamp())
           .select("warehouse_code", F.col("material_id").alias("product_id"), F.col("reorder_point").alias("p_rop"),
                   F.col("safety_stock").alias("p_ss"), F.col("max_stock").alias("p_max"), "valid_from")
           .orderBy("warehouse_code", "product_id", F.col("valid_from").desc()).toPandas()
           .drop_duplicates(["warehouse_code", "product_id"]).drop(columns="valid_from"))  # newest policy row wins
else:
    pol = pd.DataFrame(columns=["warehouse_code", "product_id", "p_rop", "p_ss", "p_max"])
print("current wb_reorder_policy rows:", len(pol))
p = p.merge(dimw, on="warehouse_key", how="left").merge(pol, on=["warehouse_code", "product_id"], how="left")
has = p["p_rop"].notna()
p.loc[has, ["reorder_point", "safety_stock", "max_stock"]] = p.loc[has, ["p_rop", "p_ss", "p_max"]].to_numpy()
p.loc[has, "policy_source"] = "wb_reorder_policy"
p["on_hand"] = p["on_hand"].clip(lower=0)
p["recommended_qty"] = np.where(p["on_hand"] <= p["reorder_point"], np.maximum(p["max_stock"] - p["on_hand"], 0), 0)
p = p.merge(cur[["product_id", "product_key"]], on="product_id").sort_values(["warehouse_key", "product_id"]).reset_index(drop=True)

out = pd.DataFrame({
    "warehouse_key": p["warehouse_key"].astype("int64"), "product_id": p["product_id"],
    "product_key": p["product_key"].astype("int64"),
    "as_of_date_key": np.int32(int(as_of.strftime("%Y%m%d"))), "on_hand_qty": p["on_hand"].astype("int32"),
    "avg_daily_demand": p["lam"].astype(float), "lead_time_days": float(LEAD_DAYS),
    "safety_stock": p["safety_stock"].astype("int32"), "reorder_point": p["reorder_point"].astype("int32"),
    "max_stock": p["max_stock"].astype("int32"), "recommended_qty": p["recommended_qty"].astype("int32"),
    "policy_source": p["policy_source"], "model_version": POLICY_VERSION})
df = (spark.createDataFrame(out)
      .withColumn("max_stock", F.col("max_stock").cast("int"))
      .withColumn("scored_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_updated_at", F.lit(scored_at).cast("timestamp"))
      .withColumn("_run_id", F.lit(run_id)))
df.write.format("delta").mode("overwrite").save(f"{ml_root}/Tables/dbo/rec_reorder")  # table created by nb_ddl_40_gold
chk = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/rec_reorder")
n_policy = chk.where(F.col("policy_source") == "wb_reorder_policy").count()
print(f"{run_id}: {chk.count()} rows, to order {chk.where('recommended_qty > 0').count()}, "
      f"from wb_reorder_policy {n_policy}, service level {chosen}")

content_hash = hashlib.sha256(  # reproducibility check (#133): table content without the per-run columns
    chk.drop("scored_at", "_updated_at", "_run_id").orderBy("warehouse_key", "product_id").toPandas()
    .to_csv(index=False).encode()).hexdigest()
print("rec_reorder content hash (no scored_at/_updated_at/_run_id):", content_hash)

summary = {"content_hash": content_hash, "sim_run_id": sim_run, "holdout": [str((origin + pd.Timedelta(days=1)).date()), str(end.date())],
           "phi": phi0, "pairs": len(pairs0), "chosen_service_level": chosen, "simulation": sim, "win_share": wins,
           "lead_draws": SEEDS, "rows": chk.count(), "distinct_keys": chk.select("warehouse_key", "product_id").distinct().count(),
           "runs_in_table": chk.select("_run_id").distinct().count(), "to_order": chk.where("recommended_qty > 0").count(),
           "from_policy": n_policy,
           "as_of": str(as_of.date())}
notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_reorder_run_summary.json",
                     json.dumps(summary, indent=2, default=str), True)  # numbers for the model card and PR

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
