"""Integration tests for the data science outputs in lh_ml (owner: DE Manager, issue #90).

Deploy checks (always run): each contract table exists in lh_ml with its contract columns, and
lh_gold exposes it through a shortcut (created by nb_ddl_40_gold, no manual step).

Data checks (skipped while a table is empty, i.e. until the scoring pipeline #96 has run):
- primary key unique; every foreign key resolves to Gold (-1 = unknown member allowed);
- scored_at is not in the future and lags the latest Gold load by at most ML_LAG_HOURS;
- overwrite tables hold exactly one scoring run;
- grain: every order still open at scoring time has a delay score; 28 forecast days per
  category x warehouse; one recommended carrier per Bundesland; reorder rows use the current product version.

    $env:SHOPPULSE_IT_WORKSPACE = "shoppulse-data-dev"
    $env:SHOPPULSE_SECRETS_FILE = "infra/secrets/sp-agent-mgr.env"   # or AZURE_* env vars (CI)
    python -m pytest tests/integration/test_ml_outputs.py -q
"""
from __future__ import annotations

import os
import pathlib

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.environ.get("SHOPPULSE_IT_WORKSPACE"),
                                reason="set SHOPPULSE_IT_WORKSPACE to test a deployed workspace")

ML = [c for c in (yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "contracts" / "gold").glob("*.yml")))
      if c["lakehouse"] == "lh_ml"]
BY_NAME = {c["table"].split(".", 1)[1]: c for c in ML}
FKS = [(c, fk) for c in ML for fk in c.get("foreign_keys", [])]
ML_LAG_HOURS = int(os.environ.get("SHOPPULSE_IT_ML_LAG_HOURS", "26"))  # daily scoring (#96) + slack
OPEN_STATUSES = "('open', 'picked', 'packed', 'shipped')"
LATE_ARRIVAL_MINUTES = 120  # orders that reached Gold after the scoring run started are not expected yet


def name(contract):
    return contract["table"].split(".", 1)[1]


def ml(contract):
    return f"lh_ml.dbo.{name(contract)}"


def scalar(sql, q):
    return sql(q)[0][0]


def require_rows(sql, contract):
    if not scalar(sql, f"SELECT COUNT(*) FROM {ml(contract)}"):
        pytest.skip(f"{name(contract)} is empty: filled by the scoring pipeline (#96)")


def test_contracts_found():
    assert set(BY_NAME) == {"pred_delivery_delay", "pred_demand_forecast", "rec_carrier", "rec_reorder"}


# ---- deploy: tables and shortcuts exist ---------------------------------------------------------

@pytest.mark.parametrize("contract", ML, ids=name)
def test_table_deployed_in_lh_ml(sql, contract):
    cols = {r[0] for r in sql(f"SELECT COLUMN_NAME FROM lh_ml.INFORMATION_SCHEMA.COLUMNS "
                              f"WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = '{name(contract)}'")}
    assert cols, f"lh_ml.dbo.{name(contract)} missing: did nb_ddl_40_gold run after the deploy?"
    want = {c["name"] for c in contract["columns"]}
    assert cols == want, f"{name(contract)}: missing {sorted(want - cols)}, unexpected {sorted(cols - want)}"


@pytest.mark.parametrize("contract", ML, ids=name)
def test_gold_shortcut(sql, contract):
    n = scalar(sql, f"SELECT COUNT(*) FROM lh_gold.INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = '{name(contract)}'")
    assert n == 1, f"lh_gold has no shortcut dbo.{name(contract)} -> lh_ml (created by nb_ddl_40_gold)"


# ---- data: keys ----------------------------------------------------------------------------------

@pytest.mark.parametrize("contract", ML, ids=name)
def test_primary_key_unique(sql, contract):
    require_rows(sql, contract)
    pk = ", ".join(f"[{k}]" for k in contract["primary_key"])
    dupes = sql(f"SELECT TOP 5 {pk}, COUNT(*) FROM {ml(contract)} GROUP BY {pk} HAVING COUNT(*) > 1")
    assert not dupes, f"{name(contract)}: duplicate primary key {contract['primary_key']}, e.g. {[tuple(d) for d in dupes]}"


@pytest.mark.parametrize("contract,fk", FKS, ids=lambda x: name(x) if "table" in x else x["column"])
def test_foreign_key_resolves(sql, contract, fk):
    require_rows(sql, contract)
    _, table, ref_col = fk["ref"].split(".")
    col = fk["column"]
    bad = sql(f"SELECT TOP 5 t.[{col}], COUNT(*) FROM {ml(contract)} t LEFT JOIN lh_gold.dbo.{table} r ON r.[{ref_col}] = t.[{col}] "
              f"WHERE r.[{ref_col}] IS NULL AND t.[{col}] <> -1 GROUP BY t.[{col}]")
    assert not bad, f"{name(contract)}.{col} -> {fk['ref']}: values without a parent, e.g. {[(r[0], r[1]) for r in bad]}"


# ---- data: freshness and runs --------------------------------------------------------------------

@pytest.mark.parametrize("contract", ML, ids=name)
def test_scored_at_fresh(sql, contract):
    require_rows(sql, contract)
    future, lag = sql(f"SELECT DATEDIFF(minute, SYSUTCDATETIME(), MAX(scored_at)), "
                      f"DATEDIFF(hour, MAX(scored_at), (SELECT MAX(_updated_at) FROM lh_gold.dbo.fact_delivery)) "
                      f"FROM {ml(contract)}")[0]
    assert future <= 5, f"{name(contract)}: scored_at {future} minutes in the future"
    assert lag is None or lag <= ML_LAG_HOURS, (f"{name(contract)}: last score is {lag} h older than the latest Gold load "
                                                f"(limit {ML_LAG_HOURS} h): is the scoring pipeline (#96) running?")


@pytest.mark.parametrize("contract", [c for c in ML if c["load"] == "overwrite"], ids=name)
def test_overwrite_holds_one_run(sql, contract):
    require_rows(sql, contract)
    runs = scalar(sql, f"SELECT COUNT(DISTINCT _run_id) FROM {ml(contract)}")
    assert runs == 1, f"{name(contract)} is load: overwrite but holds {runs} scoring runs (append instead of overwrite?)"


# ---- data: grain and row counts ------------------------------------------------------------------

def test_open_orders_scored(sql):
    c = BY_NAME["pred_delivery_delay"]
    require_rows(sql, c)
    missing, open_orders = sql(
        f"SELECT SUM(CASE WHEN p.delivery_key IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM lh_gold.dbo.fact_delivery f "
        f"LEFT JOIN {ml(c)} p ON p.delivery_key = f.delivery_key "
        f"WHERE f.delivery_status IN {OPEN_STATUSES} "
        f"AND f.purchase_ts <= DATEADD(minute, -{LATE_ARRIVAL_MINUTES}, (SELECT MAX(scored_at) FROM {ml(c)}))")[0]
    assert not missing, f"{missing} of {open_orders} orders open before the last scoring run have no row in pred_delivery_delay"
    extra = scalar(sql, f"SELECT COUNT(*) FROM {ml(c)} p JOIN lh_gold.dbo.fact_delivery f ON f.delivery_key = p.delivery_key "
                        f"WHERE p.order_id <> f.order_id")
    assert extra == 0, f"{extra} predictions whose order_id differs from fact_delivery for the same delivery_key"


def test_forecast_has_28_days_per_series(sql):
    c = BY_NAME["pred_demand_forecast"]
    require_rows(sql, c)
    bad = sql(f"SELECT TOP 5 category_en, warehouse_key, COUNT(*), COUNT(DISTINCT horizon_day), COUNT(DISTINCT forecast_date_key) "
              f"FROM {ml(c)} GROUP BY category_en, warehouse_key "
              f"HAVING COUNT(*) <> 28 OR COUNT(DISTINCT horizon_day) <> 28 OR COUNT(DISTINCT forecast_date_key) <> 28")
    assert not bad, f"pred_demand_forecast: series without exactly 28 days, e.g. {[tuple(r) for r in bad]}"
    unknown = scalar(sql, f"SELECT COUNT(*) FROM {ml(c)} t LEFT JOIN (SELECT DISTINCT category_en FROM lh_gold.dbo.dim_product) p "
                          f"ON p.category_en = t.category_en WHERE p.category_en IS NULL")
    assert unknown == 0, f"pred_demand_forecast: {unknown} rows with a category_en not in dim_product"


def test_one_recommended_carrier_per_region(sql):
    c = BY_NAME["rec_carrier"]
    require_rows(sql, c)
    bad = sql(f"SELECT TOP 5 region_code, SUM(CASE WHEN is_recommended = 1 THEN 1 ELSE 0 END), "
              f"SUM(CASE WHEN is_recommended = 1 AND carrier_rank = 1 THEN 1 ELSE 0 END), COUNT(DISTINCT carrier_rank), COUNT(*) "
              f"FROM {ml(c)} GROUP BY region_code "
              f"HAVING SUM(CASE WHEN is_recommended = 1 THEN 1 ELSE 0 END) <> 1 "
              f"OR SUM(CASE WHEN is_recommended = 1 AND carrier_rank = 1 THEN 1 ELSE 0 END) <> 1 "
              f"OR COUNT(DISTINCT carrier_rank) <> COUNT(*)")
    assert not bad, ("rec_carrier: each Bundesland needs exactly one recommended carrier at rank 1 and distinct ranks; "
                     f"(region, recommended, recommended at rank 1, ranks, rows): {[tuple(r) for r in bad]}")
    regions = {r[0] for r in sql("SELECT DISTINCT region_code FROM lh_gold.dbo.dim_geography")}
    unknown = {r[0] for r in sql(f"SELECT DISTINCT region_code FROM {ml(c)}")} - regions
    assert not unknown, f"rec_carrier: region_code not in dim_geography: {sorted(unknown)}"


def test_reorder_uses_current_product_version(sql):
    c = BY_NAME["rec_reorder"]
    require_rows(sql, c)
    bad = sql(f"SELECT TOP 5 r.warehouse_key, r.product_id, r.product_key FROM {ml(c)} r "
              f"LEFT JOIN lh_gold.dbo.dim_product p ON p.product_key = r.product_key AND p.product_id = r.product_id AND p.is_current = 1 "
              f"WHERE p.product_key IS NULL")
    assert not bad, f"rec_reorder: product_key is not the current dim_product version of product_id, e.g. {[tuple(r) for r in bad]}"
