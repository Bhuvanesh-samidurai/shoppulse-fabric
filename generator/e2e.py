"""End-to-end count check for a virtual window (owner: DE1, issue #28).

    python -m generator.e2e --agent de1 --from 2025-08-01 --to 2025-08-08T12:00

Compares what the replayer should have delivered for [from, to) with what is actually in the agent's
feature workspace: sqldb_shop, the Bronze mirror shortcuts, the KQL hot path (distinct event_id) and the
Bronze contract event tables (after nb_ingest_events). Also checks that no order shows a milestone that
lies after `to` (progressive status). With --silver (#36, after nb_silver_orders / nb_silver_events) it also
checks the Silver order, line and event counts and that every Silver order has the same status as its Bronze
mirror row (later milestones were picked up). Exit code 1 on any mismatch.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import pandas as pd
import requests

from generator import OUT
from generator.onelake import workspace
from generator.replay import feature_sqldb, window_events

API = "https://api.fabric.microsoft.com/v1"


def expected(tables, start, end, opening=False) -> dict[str, int]:
    from generator.stock import opening_events, with_stock

    soh = tables["sales_order_header"]
    ids = set(soh[(soh["purchase_ts"] >= start) & (soh["purchase_ts"] < end)]["order_id"])
    every = with_stock(window_events(tables))
    evs = [e for e in every if start <= e.ts < end] + (opening_events(every, start) if opening else [])
    return {"orders": len(ids), "order_items": int(tables["sales_order_item"]["order_id"].isin(ids).sum()),
            "wms_events": sum(e.stream == "wms" for e in evs), "carrier_events": sum(e.stream == "carrier" for e in evs)}


def lakehouse_queries(silver: bool) -> dict[str, str]:
    """T-SQL for the lakehouse checks, run on the lakehouse SQL analytics endpoint (database lh_bronze; Silver by
    three-part name). Each takes the window (start, end) as its two parameters. No deltalake: Smart App Control
    blocks its native library on the laptop (#52)."""
    w = "{c} >= ? AND {c} < ?"
    q = {
        "bronze_mirror_orders": f"SELECT COUNT(*) FROM dbo.shop_sales_order_header WHERE {w.format(c='purchase_ts')}",
        "bronze_wms_events": f"SELECT COUNT(DISTINCT event_id) FROM dbo.wms_event WHERE {w.format(c='event_ts')}",
        "bronze_carrier_events": f"SELECT COUNT(DISTINCT event_id) FROM dbo.carrier_event WHERE {w.format(c='event_ts')}",
    }
    if silver:
        q |= {
            "silver_orders": f"SELECT COUNT(*) FROM lh_silver.dbo.sales_order WHERE {w.format(c='purchase_ts')}",
            "silver_order_lines": "SELECT COUNT(*) FROM lh_silver.dbo.order_line l JOIN lh_silver.dbo.sales_order s "
                                  f"ON s.order_id = l.order_id WHERE {w.format(c='s.purchase_ts')}",
            "silver_status_differs": "SELECT COUNT(*) FROM dbo.shop_sales_order_header b JOIN lh_silver.dbo.sales_order s "
                                     f"ON s.order_id = b.order_id WHERE {w.format(c='b.purchase_ts')} AND s.order_status <> b.order_status",
            "silver_wms_movements": f"SELECT COUNT(DISTINCT event_id) FROM lh_silver.dbo.wms_movement WHERE {w.format(c='event_ts')}",
            "silver_shipment_events": f"SELECT COUNT(DISTINCT event_id) FROM lh_silver.dbo.shipment_event WHERE {w.format(c='event_ts')}",
        }
    return q


def refresh_sql_endpoints(ws: str, h: dict, names: list[str], wait_s: int = 180) -> None:
    """Sync SQL analytics endpoint metadata with the Delta tables (it lags, especially after a capacity resume)."""
    import time

    for ep in requests.get(f"{API}/workspaces/{ws}/sqlEndpoints", headers=h, timeout=60).json()["value"]:
        if ep["displayName"] not in names:
            continue
        r = requests.post(f"{API}/workspaces/{ws}/sqlEndpoints/{ep['id']}/refreshMetadata", headers=h, json={}, timeout=180)
        t0 = time.time()
        while r.status_code == 202 and time.time() - t0 < wait_s:
            time.sleep(5)
            if requests.get(r.headers["Location"], headers=h, timeout=60).json().get("status") in ("Succeeded", "Failed"):
                break


def actual(agent, start, end, silver=False) -> dict[str, int]:
    import struct

    import pyodbc

    server, database, cred = feature_sqldb(agent)
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={server};Database={database};Encrypt=yes",
                          attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)})
    q = lambda sql: conn.cursor().execute(sql, start.to_pydatetime(), end.to_pydatetime()).fetchone()[0]
    out = {
        "orders": q("SELECT COUNT(*) FROM shop.sales_order_header WHERE purchase_ts >= ? AND purchase_ts < ?"),
        "order_items": q("SELECT COUNT(*) FROM shop.sales_order_item i JOIN shop.sales_order_header h ON h.order_id = i.order_id "
                         "WHERE h.purchase_ts >= ? AND h.purchase_ts < ?"),
        "future_milestones_in_sql": conn.cursor().execute(
            "SELECT COUNT(*) FROM shop.sales_order_header WHERE purchase_ts >= ? AND purchase_ts < ? AND "
            "(approved_ts >= ? OR carrier_handover_ts >= ? OR delivered_ts >= ?)",
            start.to_pydatetime(), end.to_pydatetime(), *[end.to_pydatetime()] * 3).fetchone()[0],
    }
    conn.close()

    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == workspace(agent))
    lakehouses = {i["displayName"]: i["id"] for i in
                  requests.get(f"{API}/workspaces/{ws}/items?type=Lakehouse", headers=h, timeout=60).json()["value"]}
    refresh_sql_endpoints(ws, h, ["lh_bronze", "lh_silver"] if silver else ["lh_bronze"])
    ep = requests.get(f"{API}/workspaces/{ws}/lakehouses/{lakehouses['lh_bronze']}", headers=h,
                      timeout=60).json()["properties"]["sqlEndpointProperties"]["connectionString"]
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    lk = pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={ep};Database=lh_bronze;Encrypt=yes",
                        attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, timeout=120)
    for key, sql in lakehouse_queries(silver).items():
        out[key] = lk.cursor().execute(sql, start.to_pydatetime(), end.to_pydatetime()).fetchone()[0]
    lk.close()

    db = next(d for d in requests.get(f"{API}/workspaces/{ws}/kqlDatabases", headers=h, timeout=60).json()["value"]
              if d["displayName"] == "kqldb_shoppulse")
    kt = cred.get_token("https://kusto.kusto.windows.net/.default").token
    for t, key in [("wms_event", "kql_wms_events"), ("carrier_event", "kql_carrier_events")]:
        csl = f"{t} | where event_ts >= datetime({start.isoformat()}) and event_ts < datetime({end.isoformat()}) | summarize count_distinct(event_id)"  # exact; dcount() is an estimate
        r = requests.post(f"{db['properties']['queryServiceUri']}/v1/rest/query", headers={"Authorization": f"Bearer {kt}"},
                          json={"db": db["id"], "csl": csl}, timeout=60)
        out[key] = r.json()["Tables"][0]["Rows"][0][0]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agent", required=True)
    ap.add_argument("--from", dest="start", required=True, type=pd.Timestamp)
    ap.add_argument("--to", dest="end", required=True, type=pd.Timestamp)
    ap.add_argument("--dir", type=pathlib.Path, default=OUT / "sample_0.05")
    ap.add_argument("--silver", action="store_true", help="also check Silver (after nb_silver_orders / nb_silver_events)")
    ap.add_argument("--opening", action="store_true", help="--from is where `replay run --start` began (opening balances sent)")
    a = ap.parse_args()
    tables = {n: pd.read_parquet(a.dir / f"{n}.parquet") for n in
              ["customer", "material", "vendor", "sales_order_header", "sales_order_item", "payment", "review"]}
    exp, act = expected(tables, a.start, a.end, a.opening), actual(a.agent, a.start, a.end, a.silver)
    checks = {
        "sql orders": (exp["orders"], act["orders"]),
        "sql order items": (exp["order_items"], act["order_items"]),
        "sql future milestones (must be 0)": (0, act["future_milestones_in_sql"]),
        "bronze mirror orders": (exp["orders"], act["bronze_mirror_orders"]),
        "kql wms events (distinct)": (exp["wms_events"], act["kql_wms_events"]),
        "kql carrier events (distinct)": (exp["carrier_events"], act["kql_carrier_events"]),
        "bronze wms_event": (exp["wms_events"], act["bronze_wms_events"]),
        "bronze carrier_event": (exp["carrier_events"], act["bronze_carrier_events"]),
    }
    if a.silver:
        checks |= {
            "silver sales_order": (exp["orders"], act["silver_orders"]),
            "silver order_line": (exp["order_items"], act["silver_order_lines"]),
            "silver status = bronze status (diffs)": (0, act["silver_status_differs"]),
            "silver wms_movement": (exp["wms_events"], act["silver_wms_movements"]),
            "silver shipment_event": (exp["carrier_events"], act["silver_shipment_events"]),
        }
    for k, (e, v) in checks.items():
        print(f"{'OK ' if e == v else 'BAD'} {k:36} expected {e:6}  actual {v}")
    print(json.dumps({"window": [str(a.start), str(a.end)]}))
    return 0 if all(e == v for e, v in checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
