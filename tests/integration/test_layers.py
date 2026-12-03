"""Integration tests Bronze -> Silver -> Gold on a deployed workspace (owner: DE Manager, issue #42).

Contract-driven checks through the lakehouse SQL analytics endpoint (pyodbc; no Spark, no deltalake):
- primary keys unique in every Silver and Gold table;
- every foreign key resolves (Gold: -1 = unknown member is allowed);
- Bronze -> Silver -> Gold row counts reconcile (minus quarantined keys);
- no PII column in Gold;
- optional: Gold freshness < 20 min while a replay runs; stock on hand never negative (clean environment).

Skipped unless a workspace is given:

    $env:SHOPPULSE_IT_WORKSPACE = "shoppulse-data-dev"          # or shoppulse-feat-<agent>
    $env:SHOPPULSE_SECRETS_FILE = "infra/secrets/sp-agent-mgr.env"  # or AZURE_* env vars (CI)
    $env:SHOPPULSE_IT_REPLAY_RUNNING = "1"   # optional: assert Gold freshness
    $env:SHOPPULSE_IT_CLEAN = "1"            # optional: assert stock on hand >= 0 (fresh environment only)
    python -m pytest tests/integration -q
"""
from __future__ import annotations

import os
import pathlib
import struct
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKSPACE = os.environ.get("SHOPPULSE_IT_WORKSPACE")
pytestmark = pytest.mark.skipif(not WORKSPACE, reason="set SHOPPULSE_IT_WORKSPACE to test a deployed workspace")
API = "https://api.fabric.microsoft.com/v1"
PII = {"customer_unique_id", "comment_en", "title", "message"}
FRESH_MINUTES = 20


def contracts(layer):
    return [yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "contracts" / layer).glob("*.yml"))]


def tname(contract):
    """Three-part name of a contract table on the SQL endpoint, e.g. lh_silver.dbo.customer."""
    schema, name = contract["table"].split(".", 1)
    return f"{contract['lakehouse']}.{'ops' if schema == 'ops' else 'dbo'}.{name}"


def ref_name(ref):
    layer, table, col = ref.split(".")
    return f"lh_{layer}.dbo.{table}", col


TABLES = [c for layer in ("silver", "gold") for c in contracts(layer)]
FKS = [(c, fk) for c in TABLES for fk in c.get("foreign_keys", [])]


@pytest.fixture(scope="module")
def sql():
    pyodbc = pytest.importorskip("pyodbc")
    requests = pytest.importorskip("requests")
    from azure.identity import ClientSecretCredential

    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    sys.path.insert(0, str(ROOT))
    from deploy import load_secrets

    from generator.e2e import refresh_sql_endpoints

    s = load_secrets(os.environ.get("SHOPPULSE_SECRETS_FILE"))
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == WORKSPACE)
    lh = {i["displayName"]: i["id"] for i in requests.get(f"{API}/workspaces/{ws}/items?type=Lakehouse", headers=h, timeout=60).json()["value"]}
    refresh_sql_endpoints(ws, h, ["lh_bronze", "lh_silver", "lh_gold"])
    ep = requests.get(f"{API}/workspaces/{ws}/lakehouses/{lh['lh_gold']}", headers=h, timeout=60).json()["properties"]["sqlEndpointProperties"]["connectionString"]
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={ep};Database=lh_gold;Encrypt=yes",
                          attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, timeout=120)
    yield lambda q: conn.cursor().execute(q).fetchall()
    conn.close()


def scalar(sql, q):
    return sql(q)[0][0]


@pytest.mark.parametrize("contract", TABLES, ids=lambda c: c["table"])
def test_primary_key_unique(sql, contract):
    pk = ", ".join(f"[{k}]" for k in contract["primary_key"])
    dupes = sql(f"SELECT TOP 5 {pk}, COUNT(*) FROM {tname(contract)} GROUP BY {pk} HAVING COUNT(*) > 1")
    assert not dupes, f"{contract['table']}: duplicate primary key {contract['primary_key']}, e.g. {[tuple(d) for d in dupes]}"


@pytest.mark.parametrize("contract,fk", FKS, ids=lambda x: x["table"] if "table" in x else x["column"])
def test_foreign_key_resolves(sql, contract, fk):
    ref_table, ref_col = ref_name(fk["ref"])
    col = fk["column"]
    unknown_ok = f" AND t.[{col}] <> -1" if contract["layer"] == "gold" else ""
    bad = sql(f"SELECT TOP 5 t.[{col}], COUNT(*) FROM {tname(contract)} t LEFT JOIN {ref_table} r ON r.[{ref_col}] = t.[{col}] "
              f"WHERE r.[{ref_col}] IS NULL AND t.[{col}] IS NOT NULL{unknown_ok} GROUP BY t.[{col}]")
    assert not bad, (f"{contract['table']}.{col} -> {fk['ref']}: {len(bad)}+ value(s) without a parent, "
                     f"e.g. {[(r[0], r[1]) for r in bad]}")


RECONCILE = [  # (Silver table, Gold fact): one fact row per Silver row
    ("sales_order", "fact_delivery"), ("order_line", "fact_order_line"), ("payment", "fact_payment"), ("review", "fact_review")]


@pytest.mark.parametrize("silver,gold", RECONCILE)
def test_silver_to_gold_counts(sql, silver, gold):
    s, g = scalar(sql, f"SELECT COUNT(*) FROM lh_silver.dbo.{silver}"), scalar(sql, f"SELECT COUNT(*) FROM lh_gold.dbo.{gold}")
    q = scalar(sql, f"SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = '_quarantine_{gold}'")
    quarantined = scalar(sql, f"SELECT COUNT(*) FROM lh_gold.dbo._quarantine_{gold}") if q else 0
    assert g == s or (g < s and s - g <= quarantined), f"silver.{silver} {s} rows vs gold.{gold} {g} rows ({quarantined} quarantined)"


BRONZE_TO_SILVER = [("shop_sales_order_header", "order_id", "sales_order", "order_id"),
                    ("shop_sales_order_item", "order_id, item_no", "order_line", "order_id, item_no"),
                    ("shop_customer", "customer_id", "customer", "customer_id")]


@pytest.mark.parametrize("bronze,bkey,silver,skey", BRONZE_TO_SILVER, ids=lambda x: x if isinstance(x, str) and "_" in x else None)
def test_bronze_to_silver_keys(sql, bronze, bkey, silver, skey):
    on = " AND ".join(f"b.{k.strip()} = s.{k.strip()}" for k in skey.split(","))
    first = skey.split(",")[0].strip()
    orphans = scalar(sql, f"SELECT COUNT(*) FROM lh_silver.dbo.{silver} s LEFT JOIN lh_bronze.dbo.{bronze} b ON {on} WHERE b.{first} IS NULL")
    assert orphans == 0, f"silver.{silver}: {orphans} rows whose key is not in bronze.{bronze} (deletes not propagated?)"
    missing = scalar(sql, f"SELECT COUNT(*) FROM lh_bronze.dbo.{bronze} b LEFT JOIN lh_silver.dbo.{silver} s ON {on} WHERE s.{first} IS NULL")
    q = scalar(sql, f"SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = '_quarantine_{silver}' AND TABLE_SCHEMA = 'dbo'")
    quarantined = scalar(sql, f"SELECT COUNT(DISTINCT CONCAT({bkey})) FROM lh_silver.dbo._quarantine_{silver}") if q else 0
    assert missing <= quarantined, f"bronze.{bronze}: {missing} keys missing in silver.{silver}, only {quarantined} quarantined"


def test_no_pii_column_in_gold(sql):
    cols = sql("SELECT TABLE_NAME, COLUMN_NAME FROM lh_gold.INFORMATION_SCHEMA.COLUMNS")
    leaked = [(t, c) for t, c in cols if c.lower() in PII]
    assert not leaked, f"PII columns in Gold: {leaked}"


@pytest.mark.skipif(os.environ.get("SHOPPULSE_IT_REPLAY_RUNNING") != "1", reason="only while a replay runs")
def test_gold_is_fresh(sql):
    age = scalar(sql, "SELECT DATEDIFF(minute, MAX(_updated_at), SYSUTCDATETIME()) FROM lh_gold.dbo.fact_delivery")
    assert age is not None and age < FRESH_MINUTES, f"gold.fact_delivery last updated {age} minutes ago (limit {FRESH_MINUTES})"


@pytest.mark.skipif(os.environ.get("SHOPPULSE_IT_CLEAN") != "1", reason="only in an environment fed from one replay start")
def test_stock_never_negative(sql):
    bad = sql("SELECT TOP 5 snapshot_date_key, warehouse_key, product_key, on_hand_qty FROM lh_gold.dbo.fact_stock_snapshot WHERE on_hand_qty < 0")
    assert not bad, f"gold.fact_stock_snapshot: negative on hand, e.g. {[tuple(r) for r in bad]}"
