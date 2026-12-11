"""KPI measures of sm_shoppulse equal the same numbers computed in SQL on Gold (owner: BI, issue #72).

Each case: a DAX expression evaluated on the deployed semantic model (XMLA endpoint, as a service principal; see xmla_query.ps1) and a T-SQL query on
the Gold lakehouse SQL endpoint of the environment the model reads. Values must match within 0.01%.

Skipped unless a workspace is given:

    $env:SHOPPULSE_DAX_WORKSPACE = "shoppulse-feat-bi"          # where sm_shoppulse is deployed
    $env:SHOPPULSE_DAX_SECRETS = "infra/secrets/sp-agent-bi.env" # identity for the DAX queries
    $env:SHOPPULSE_SQL_WORKSPACE = "shoppulse-data-dev"         # Gold the model reads
    $env:SHOPPULSE_SQL_SECRETS = "infra/secrets/sp-agent-mgr.env" # identity with SQL endpoint read on that Gold
    python -m pytest tests/dax -q
"""
from __future__ import annotations

import os
import pathlib
import shutil
import struct
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(__file__).resolve().parents[2]
DAX_WS = os.environ.get("SHOPPULSE_DAX_WORKSPACE")
pytestmark = pytest.mark.skipif(not DAX_WS, reason="set SHOPPULSE_DAX_WORKSPACE to test a deployed model")
FAB, PBI = "https://api.fabric.microsoft.com/v1", "https://api.powerbi.com/v1.0/myorg"
TOLERANCE = 0.0001

_OPEN_RISK = ("SELECT COUNT(*) FROM dbo.pred_delivery_delay p JOIN dbo.fact_delivery d ON d.delivery_key = p.delivery_key "
              "WHERE d.delivery_status IN ('open', 'picked', 'packed', 'shipped')")

# (name, DAX expression, T-SQL returning one number on lh_gold)
CASES = [
    ("GMV Gross", "[GMV Gross]", "SELECT SUM(gross_amount) FROM dbo.fact_order_line"),
    ("GMV Net", "[GMV Net]", "SELECT SUM(net_amount) FROM dbo.fact_order_line"),
    ("Orders", "[Orders]", "SELECT COUNT(DISTINCT order_id) FROM dbo.fact_order_line"),
    ("Order Lines", "[Order Lines]", "SELECT COUNT(*) FROM dbo.fact_order_line"),
    ("Payment Amount", "[Payment Amount]", "SELECT SUM(amount) FROM dbo.fact_payment"),
    ("On-Time %", "[On-Time %]", "SELECT AVG(CASE WHEN is_on_time = 1 THEN 1.0 ELSE 0 END) FROM dbo.fact_delivery WHERE is_on_time IS NOT NULL"),
    ("OTIF %", "[OTIF %]", "SELECT AVG(CASE WHEN is_otif = 1 THEN 1.0 ELSE 0 END) FROM dbo.fact_delivery WHERE is_otif IS NOT NULL"),
    ("Avg Delivery Days", "[Avg Delivery Days]", "SELECT AVG(delivery_days) FROM dbo.fact_delivery"),
    ("Avg Pick-to-Ship Hours", "[Avg Pick-to-Ship Hours]", "SELECT AVG(pick_to_ship_hours) FROM dbo.fact_delivery"),
    ("Returned Items", "[Returned Items]", "SELECT SUM(quantity) FROM dbo.fact_return"),
    ("Return Rate", "[Return Rate]",
     "SELECT CAST((SELECT SUM(quantity) FROM dbo.fact_return) AS float) / (SELECT COUNT(*) FROM dbo.fact_order_line)"),
    ("Stock On Hand", "[Stock On Hand]",
     ("SELECT SUM(s.on_hand_qty) FROM dbo.fact_stock_snapshot s JOIN (SELECT warehouse_key, product_key, MAX(snapshot_date_key) k "
      "FROM dbo.fact_stock_snapshot GROUP BY warehouse_key, product_key) m ON m.warehouse_key = s.warehouse_key "
      "AND m.product_key = s.product_key AND m.k = s.snapshot_date_key")),
    ("Reviews", "[Reviews]", "SELECT COUNT(*) FROM dbo.fact_review"),
    ("Avg Review Score", "[Avg Review Score]", "SELECT AVG(CAST(score AS float)) FROM dbo.fact_review"),
    ("Avg Sentiment", "[Avg Sentiment]", "SELECT AVG(sentiment_score) FROM dbo.fact_review"),
    ("Negative Review %", "[Negative Review %]",
     "SELECT AVG(CASE WHEN sentiment_label = 'negative' THEN 1.0 ELSE 0 END) FROM dbo.fact_review WHERE sentiment_label IS NOT NULL"),
    ("GMV Gross BY", "CALCULATE([GMV Gross], Customer[Region Code] = \"BY\")",
     "SELECT SUM(f.gross_amount) FROM dbo.fact_order_line f JOIN dbo.dim_customer c ON c.customer_key = f.customer_key WHERE c.region_code = 'BY'"),
    # Data science outputs (#97). Empty tables give None on both sides, which passes.
    ("Open Orders Scored", "[Open Orders Scored]", _OPEN_RISK),
    ("High-Risk Open Orders", "[High-Risk Open Orders]", _OPEN_RISK + " AND p.risk_band = 'high'"),
    ("Medium-Risk Open Orders", "[Medium-Risk Open Orders]", _OPEN_RISK + " AND p.risk_band = 'medium'"),
    ("Avg Late Probability", "[Avg Late Probability]", _OPEN_RISK.replace("COUNT(*)", "AVG(p.late_probability)")),
    ("Forecast Units", "[Forecast Units]", "SELECT SUM(final_qty) FROM dbo.pred_demand_forecast"),
    ("Model Forecast Units", "[Model Forecast Units]", "SELECT SUM(forecast_qty) FROM dbo.pred_demand_forecast"),
    ("Actual Units Last 28 Days", "[Actual Units Last 28 Days]",
     ("SELECT COUNT(*) FROM dbo.fact_order_line f JOIN dbo.dim_product p ON p.product_key = f.product_key "
      "WHERE p.category_en IN (SELECT category_en FROM dbo.pred_demand_forecast) "
      "AND f.order_date_key > (SELECT CAST(CONVERT(char(8), DATEADD(day, -28, CAST(CAST(MAX(order_date_key) AS char(8)) AS date)), 112) AS int) "
      "FROM dbo.fact_order_line)")),
    ("Products To Reorder", "[Products To Reorder]", "SELECT COUNT(*) FROM dbo.rec_reorder WHERE recommended_qty > 0"),
    ("Units To Order", "[Units To Order]", "SELECT SUM(recommended_qty) FROM dbo.rec_reorder"),
    ("Expected Late % Recommended", "[Expected Late % Recommended]",
     "SELECT AVG(expected_late_rate) FROM dbo.rec_carrier WHERE is_recommended = 1"),
    ("Expected Late % Current Mix", "[Expected Late % Current Mix]",
     "SELECT SUM(expected_late_rate * current_share) / SUM(current_share) FROM dbo.rec_carrier"),
    ("Parcels Observed", "[Parcels Observed]", "SELECT SUM(deliveries_observed) FROM dbo.rec_carrier"),
    ("Expected Late % Recommended BY", "CALCULATE([Expected Late % Recommended], Geography[Region Code] = \"BY\")",
     "SELECT AVG(expected_late_rate) FROM dbo.rec_carrier WHERE region_code = 'BY' AND is_recommended = 1"),
]


def _cred(secrets_file):
    from azure.identity import ClientSecretCredential

    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    from deploy import load_secrets

    s = load_secrets(secrets_file)
    return ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])


@pytest.fixture(scope="module")
def dax():
    # XMLA endpoint, not executeQueries: that API rejects service principals on models with RLS (401), and
    # workspace Contributor and above are not filtered by RLS over XMLA. Needs PowerShell 7 (pwsh) + ADOMD.NET.
    ps = shutil.which("pwsh")
    if not ps:
        pytest.skip("PowerShell 7 (pwsh) needed for the XMLA query helper")
    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    from deploy import load_secrets

    env = {**os.environ, **{k: v for k, v in load_secrets(os.environ.get("SHOPPULSE_DAX_SECRETS")).items() if k.startswith("AZURE_")}}

    def run(expr):
        r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-File", str(HERE / "xmla_query.ps1"),
                            "-Workspace", DAX_WS, "-Model", "sm_shoppulse", "-Expression", expr],
                           check=False, env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, f"XMLA query failed: {r.stderr.strip()[:400]}"
        out = r.stdout.strip()
        return None if out == "null" else out
    return run


@pytest.fixture(scope="module")
def sql():
    pyodbc = pytest.importorskip("pyodbc")
    requests = pytest.importorskip("requests")
    sys.path.insert(0, str(ROOT))
    from generator.e2e import refresh_sql_endpoints

    cred = _cred(os.environ.get("SHOPPULSE_SQL_SECRETS"))
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    name = os.environ.get("SHOPPULSE_SQL_WORKSPACE", "shoppulse-data-dev")
    ws = next(w["id"] for w in requests.get(f"{FAB}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == name)
    refresh_sql_endpoints(ws, h, ["lh_gold"])
    lh = next(i["id"] for i in requests.get(f"{FAB}/workspaces/{ws}/items?type=Lakehouse", headers=h, timeout=60).json()["value"] if i["displayName"] == "lh_gold")
    ep = requests.get(f"{FAB}/workspaces/{ws}/lakehouses/{lh}", headers=h, timeout=60).json()["properties"]["sqlEndpointProperties"]["connectionString"]
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={ep};Database=lh_gold;Encrypt=yes",
                          attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, timeout=120)
    yield lambda q: conn.cursor().execute(q).fetchone()[0]
    conn.close()


@pytest.mark.parametrize("name,expr,query", CASES, ids=[c[0] for c in CASES])
def test_measure_equals_sql(dax, sql, name, expr, query):
    got, want = dax(expr), sql(query)
    want = float(want) if want is not None else None
    if want is None or got is None:
        assert got == want, f"{name}: DAX {got} vs SQL {want}"
        return
    assert abs(float(got) - want) <= TOLERANCE * max(abs(want), 1e-9), f"{name}: DAX {got} vs SQL {want}"
