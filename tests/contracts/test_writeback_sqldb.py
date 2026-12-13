"""Write-back procedures on a deployed sqldb_shop (owner: DE2, issue #165). Feature workspace only.

    $env:SHOPPULSE_IT_WORKSPACE = "shoppulse-feat-de2"
    $env:SHOPPULSE_SECRETS_FILE = "infra/secrets/sp-agent-de2.env"
    python -m pytest tests/contracts/test_writeback_sqldb.py -q -s

The calls run as the workspace identity (db_owner): Fabric SQL does not support EXECUTE AS or WITHOUT LOGIN, so
a restricted caller cannot be impersonated. What wb_writer can and cannot do is proven from the permission catalog instead.
Test rows use the key prefix ZZ-TEST and stay in the table (agents do not delete data); a re-run updates them.
"""
from __future__ import annotations

import os
import pathlib
import struct
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.environ.get("SHOPPULSE_IT_WORKSPACE"),
                                reason="set SHOPPULSE_IT_WORKSPACE to test a deployed workspace")
API = "https://api.fabric.microsoft.com/v1"
WHO = "de2.proof@example.invalid"


@pytest.fixture(scope="module")
def cur():
    pyodbc = pytest.importorskip("pyodbc")
    requests = pytest.importorskip("requests")
    from azure.identity import ClientSecretCredential

    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    from deploy import load_secrets

    s = load_secrets(os.environ.get("SHOPPULSE_SECRETS_FILE"))
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"]
              if w["displayName"] == os.environ["SHOPPULSE_IT_WORKSPACE"])
    db = next(d for d in requests.get(f"{API}/workspaces/{ws}/sqlDatabases", headers=h, timeout=60).json()["value"]
              if d["displayName"] == "sqldb_shop")
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={db['properties']['serverFqdn']};"
        f"Database={db['properties']['databaseName']};Encrypt=yes;Connection Timeout=60",
        attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, autocommit=True)
    yield conn.cursor()
    conn.close()


def history(cur, table, where):
    return cur.execute(f"SELECT COUNT(*) FROM wb.{table} FOR SYSTEM_TIME ALL WHERE {where}").fetchone()[0]


GOOD = [
    ("reorder_policy", "material_id = 'ZZ-TEST-1' AND warehouse_code = 'HAM'",
     "EXEC wb.usp_set_reorder_policy @warehouse_code='HAM', @material_id='ZZ-TEST-1', @reorder_point=50, @safety_stock=20, @max_stock=200, @note=N'proof', @changed_by=?"),
    ("forecast_override", "category_code = 'ZZ-TEST' AND warehouse_code = 'DOR'",
     "EXEC wb.usp_set_forecast_override @category_code='ZZ-TEST', @warehouse_code='DOR', @week_start='2026-12-14', @override_qty=120, @reason=N'proof', @changed_by=?"),
    ("delivery_flag", "order_id = 'ZZ-TEST-1'",
     "EXEC wb.usp_set_delivery_flag @order_id='ZZ-TEST-1', @flag_type='INVESTIGATE', @comment=N'proof', @changed_by=?"),
]
BAD = [
    ("reorder_point below safety_stock", "ck_rp_levels",
     "EXEC wb.usp_set_reorder_policy @warehouse_code='HAM', @material_id='ZZ-TEST-BAD', @reorder_point=10, @safety_stock=20, @max_stock=200, @changed_by=?"),
    ("week_start is a Tuesday", "ck_fo_monday",
     "EXEC wb.usp_set_forecast_override @category_code='ZZ-TEST', @warehouse_code='DOR', @week_start='2026-12-15', @override_qty=1, @reason=N'x', @changed_by=?"),
    ("unknown flag type", "ck_df_type",
     "EXEC wb.usp_set_delivery_flag @order_id='ZZ-TEST-BAD', @flag_type='MAYBE', @changed_by=?"),
]


@pytest.mark.parametrize("table,where,call", GOOD, ids=[g[0] for g in GOOD])
def test_good_call_inserts_then_updates_and_adds_history(cur, table, where, call):
    before = history(cur, table, where)
    cur.execute(call, WHO)
    mid = history(cur, table, where)
    cur.execute(call, WHO)  # same call again: updates the row
    after = history(cur, table, where)
    current = cur.execute(f"SELECT COUNT(*) FROM wb.{table} WHERE {where}").fetchone()[0]
    print(f"{table}: current rows {current}; rows FOR SYSTEM_TIME ALL {before} -> {mid} -> {after}")
    assert current == 1
    assert after == mid + 1, "the repeated call must leave exactly one more history row"


@pytest.mark.parametrize("label,check,call", BAD, ids=[b[1] for b in BAD])
def test_bad_call_fails_with_the_check_error(cur, label, check, call):
    with pytest.raises(Exception) as e:
        cur.execute(call, WHO)
    print(f"{label}: {str(e.value)[:200]}")
    assert check in str(e.value)


def test_missing_changed_by_is_refused(cur):
    with pytest.raises(Exception) as e:
        cur.execute("EXEC wb.usp_set_delivery_flag @order_id='ZZ-TEST-1', @flag_type='RESOLVED', @changed_by=?", "  ")
    assert "changed_by is required" in str(e.value)


def test_wb_writer_holds_execute_and_nothing_else(cur):
    rows = cur.execute(
        "SELECT p.state_desc, p.permission_name, p.class_desc, s.name FROM sys.database_permissions p "
        "JOIN sys.database_principals r ON r.principal_id = p.grantee_principal_id AND r.name = 'wb_writer' "
        "LEFT JOIN sys.schemas s ON p.class_desc = 'SCHEMA' AND s.schema_id = p.major_id ORDER BY 1, 2").fetchall()
    shown = [tuple(r) for r in rows]
    print(f"wb_writer permissions: {shown}")
    assert ("GRANT", "EXECUTE", "SCHEMA", "wb") in shown
    assert {r[1] for r in rows if r[0] == "GRANT"} == {"EXECUTE"}, "no SELECT/INSERT/UPDATE/DELETE may be granted"
