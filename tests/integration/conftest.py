"""Shared fixture for the integration tests: one SQL connection to a deployed data workspace.

Connects to the lh_gold SQL analytics endpoint; the other lakehouses of the same workspace are
reached with three-part names (lh_silver.dbo.x, lh_ml.dbo.x). Owner: DE Manager.
"""
from __future__ import annotations

import os
import pathlib
import struct
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
API = "https://api.fabric.microsoft.com/v1"
LAKEHOUSES = ["lh_bronze", "lh_silver", "lh_gold", "lh_ml"]


@pytest.fixture(scope="session")
def sql():
    workspace = os.environ.get("SHOPPULSE_IT_WORKSPACE")
    if not workspace:
        pytest.skip("set SHOPPULSE_IT_WORKSPACE to test a deployed workspace")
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
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == workspace)
    lh = {i["displayName"]: i["id"] for i in requests.get(f"{API}/workspaces/{ws}/items?type=Lakehouse", headers=h, timeout=60).json()["value"]}
    refresh_sql_endpoints(ws, h, LAKEHOUSES)
    ep = requests.get(f"{API}/workspaces/{ws}/lakehouses/{lh['lh_gold']}", headers=h, timeout=60).json()["properties"]["sqlEndpointProperties"]["connectionString"]
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={ep};Database=lh_gold;Encrypt=yes",
                          attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, timeout=120)
    yield lambda q: conn.cursor().execute(q).fetchall()
    conn.close()
