"""Export the app's sample data from Gold (Dev) to src/data/fixtures.json. Owner: BI (#161).

Aggregates and pseudonymous order ids only, no customer columns. Run from the repo root:
    python fabric/bi/app/tools/export_fixtures.py infra/secrets/sp-agent-bi.env
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import pathlib
import re
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
OUT = ROOT / "fabric" / "bi" / "app" / "packages" / "frontend" / "src" / "data" / "fixtures.json"
# The Dev Gold the semantic model reads: the one place in BI's paths that names it (sp-agent-bi can't list that workspace).
EXPRESSIONS = ROOT / "fabric" / "bi" / "sm_shoppulse.SemanticModel" / "definition" / "expressions.tmdl"


def gold_ids() -> tuple[str, str]:
    """(workspace id, lakehouse id) from the OneLake URL of the Direct Lake source."""
    found = re.search(r"onelake\.dfs\.fabric\.microsoft\.com/([0-9a-f-]{36})/([0-9a-f-]{36})",
                      EXPRESSIONS.read_text(encoding="utf-8"))
    if not found:
        raise SystemExit(f"no OneLake URL in {EXPRESSIONS}")
    return found.group(1), found.group(2)


QUERIES = {
    "warehouses": """
        WITH stock AS (
            SELECT warehouse_key, product_key, on_hand_qty,
                   ROW_NUMBER() OVER (PARTITION BY warehouse_key, product_key ORDER BY snapshot_date_key DESC) rn
            FROM dbo.fact_stock_snapshot),
        d AS (
            SELECT warehouse_key, COUNT(*) orders,
                   SUM(CASE WHEN delivery_status = 'delivered' THEN 1 ELSE 0 END) delivered,
                   SUM(CASE WHEN delivery_status IN ('open', 'picked', 'packed') THEN 1 ELSE 0 END) in_warehouse,
                   SUM(CASE WHEN delivery_status = 'shipped' THEN 1 ELSE 0 END) on_the_road,
                   AVG(CASE WHEN is_on_time IS NULL THEN NULL WHEN is_on_time = 1 THEN 1.0 ELSE 0 END) on_time_pct,
                   AVG(CASE WHEN is_otif IS NULL THEN NULL WHEN is_otif = 1 THEN 1.0 ELSE 0 END) otif_pct,
                   AVG(pick_to_ship_hours) pick_to_ship_hours
            FROM dbo.fact_delivery GROUP BY warehouse_key)
        SELECT w.warehouse_code code, w.warehouse_name name, g.city, g.lat, g.lon,
               d.orders, d.delivered, d.in_warehouse, d.on_the_road, d.on_time_pct, d.otif_pct, d.pick_to_ship_hours,
               (SELECT SUM(on_hand_qty) FROM stock s WHERE s.warehouse_key = w.warehouse_key AND s.rn = 1) stock_on_hand
        FROM dbo.dim_warehouse w
        JOIN dbo.dim_geography g ON g.geography_key = w.geography_key
        JOIN d ON d.warehouse_key = w.warehouse_key
        WHERE w.warehouse_key <> -1
        ORDER BY w.warehouse_code""",
    "regions": """
        SELECT region_code code, region_name name, AVG(lat) lat, AVG(lon) lon
        FROM dbo.dim_geography WHERE geography_key <> -1 AND lat IS NOT NULL
        GROUP BY region_code, region_name ORDER BY region_code""",
    "mapDots": """
        SELECT DISTINCT ROUND(lat, 1) lat, ROUND(lon, 1) lon
        FROM dbo.dim_geography WHERE geography_key <> -1 AND lat IS NOT NULL ORDER BY 1, 2""",
    # One truck run = warehouse x carrier x week of handover; one stop per Bundesland.
    "shipments": """
        SELECT w.warehouse_code warehouse, c.carrier_name carrier,
               CAST(DATEADD(day, -(DATEDIFF(day, '19000101', f.shipped_ts) % 7), CAST(f.shipped_ts AS date)) AS date) week,
               g.region_name region, COUNT(*) parcels
        FROM dbo.fact_delivery f
        JOIN dbo.dim_warehouse w ON w.warehouse_key = f.warehouse_key
        JOIN dbo.dim_carrier c ON c.carrier_key = f.carrier_key
        JOIN dbo.dim_geography g ON g.geography_key = f.ship_to_geography_key
        WHERE f.shipped_ts IS NOT NULL AND f.carrier_key <> -1 AND w.warehouse_key <> -1
        GROUP BY w.warehouse_code, c.carrier_name,
                 CAST(DATEADD(day, -(DATEDIFF(day, '19000101', f.shipped_ts) % 7), CAST(f.shipped_ts AS date)) AS date),
                 g.region_name
        ORDER BY week, warehouse, carrier, region""",
    "riskOrders": """
        SELECT p.order_id orderId, f.delivery_status status, w.warehouse_code warehouse, c.carrier_name carrier,
               g.region_name region, p.promised_date_key promisedDateKey, p.late_probability lateProbability,
               p.risk_band riskBand, p.top_factor topFactor, p.scored_at scoredAt
        FROM dbo.pred_delivery_delay p
        JOIN dbo.fact_delivery f ON f.delivery_key = p.delivery_key
        JOIN dbo.dim_warehouse w ON w.warehouse_key = p.warehouse_key
        JOIN dbo.dim_carrier c ON c.carrier_key = p.carrier_key
        JOIN dbo.dim_geography g ON g.geography_key = p.ship_to_geography_key
        WHERE f.delivery_status IN ('open', 'picked', 'packed', 'shipped')
        ORDER BY p.late_probability DESC""",
    "forecast": """
        SELECT w.warehouse_code warehouse, p.category_en category, p.forecast_date_key dateKey,
               p.forecast_qty forecastQty, p.final_qty finalQty, p.scored_at scoredAt
        FROM dbo.pred_demand_forecast p
        JOIN dbo.dim_warehouse w ON w.warehouse_key = p.warehouse_key
        ORDER BY warehouse, category, dateKey""",
    "reorder": """
        SELECT TOP 60 w.warehouse_code warehouse, r.product_id productId, d.category_en category,
               r.on_hand_qty onHand, r.reorder_point reorderPoint, r.safety_stock safetyStock, r.max_stock maxStock,
               r.recommended_qty recommendedQty, r.avg_daily_demand avgDailyDemand, r.as_of_date_key asOfDateKey
        FROM dbo.rec_reorder r
        JOIN dbo.dim_warehouse w ON w.warehouse_key = r.warehouse_key
        JOIN dbo.dim_product d ON d.product_key = r.product_key
        ORDER BY r.recommended_qty DESC, r.avg_daily_demand DESC, w.warehouse_code, r.product_id""",
    # One row per order: the grain behind every filter in the app. No customer columns.
    "orders": """
        WITH line AS (
            SELECT l.order_id, SUM(l.gross_amount) gross, SUM(l.net_amount) net, SUM(l.freight_amount) freight,
                   COUNT(*) items, MAX(p.category_en) category
            FROM dbo.fact_order_line l JOIN dbo.dim_product p ON p.product_key = l.product_key
            GROUP BY l.order_id),
        ret AS (SELECT order_id, SUM(quantity) returned, SUM(refund_amount) refund FROM dbo.fact_return GROUP BY order_id),
        rev AS (SELECT order_id, MIN(score) score, MIN(sentiment_label) sentiment, MIN(topic) topic
                FROM dbo.fact_review GROUP BY order_id)
        SELECT f.order_id id, CAST(f.purchase_ts AS date) date, w.warehouse_code warehouse, c.carrier_name carrier,
               g.region_name region, f.delivery_status status, line.category, line.items, line.gross, line.net, line.freight,
               f.picked_ts pickedTs, f.packed_ts packedTs, f.shipped_ts shippedTs, f.delivered_ts deliveredTs,
               NULLIF(f.promised_date_key, -1) promisedDateKey, CAST(f.is_on_time AS int) onTime,
               CAST(f.is_in_full AS int) inFull, f.pick_to_ship_hours pickToShipHours,
               COALESCE(ret.returned, 0) returned, COALESCE(ret.refund, 0) refund, rev.score, rev.sentiment, rev.topic
        FROM dbo.fact_delivery f
        JOIN dbo.dim_warehouse w ON w.warehouse_key = f.warehouse_key
        JOIN dbo.dim_carrier c ON c.carrier_key = f.carrier_key
        JOIN dbo.dim_geography g ON g.geography_key = f.ship_to_geography_key
        LEFT JOIN line ON line.order_id = f.order_id
        LEFT JOIN ret ON ret.order_id = f.order_id
        LEFT JOIN rev ON rev.order_id = f.order_id
        ORDER BY f.purchase_ts, f.order_id""",
    # Rows already written back (current state, no user names). Empty until nb_gold_load_wb has loaded any.
    "savedDecisions": """
        SELECT 'flag' kind, order_id target, flag_type value, comment note, changed_at changedAt FROM dbo.wb_delivery_flag
        UNION ALL
        SELECT 'override', CONCAT(warehouse_code, ' ', category_code, ' ', week_start), CAST(override_qty AS varchar(20)),
               reason, changed_at FROM dbo.wb_forecast_override
        UNION ALL
        SELECT 'policy', CONCAT(warehouse_code, ' ', material_id), CONCAT(safety_stock, ' / ', reorder_point, ' / ', max_stock),
               note, changed_at FROM dbo.wb_reorder_policy""",
    "meta": """
        SELECT CAST(MAX(purchase_ts) AS date) lastOrderDate, COUNT(*) orders FROM dbo.fact_delivery""",
}


def plain(value):
    """SQL value -> JSON value."""
    if isinstance(value, decimal.Decimal):
        value = float(value)
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()[:19]
    return value


def main(secrets_file: str) -> None:
    import pyodbc
    import requests
    from azure.identity import ClientSecretCredential

    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    from deploy import load_secrets

    s = load_secrets(secrets_file)
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    workspace, lakehouse = gold_ids()
    r = requests.get(f"https://api.fabric.microsoft.com/v1/workspaces/{workspace}/lakehouses/{lakehouse}",
                     headers=h, timeout=60)
    r.raise_for_status()
    server = r.json()["properties"]["sqlEndpointProperties"]["connectionString"]
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    conn = pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={server};Database=lh_gold;Encrypt=yes",
        attrs_before={1256: struct.pack(f"<I{len(tok)}s", len(tok), tok)}, timeout=120)
    data = {}
    for name, query in QUERIES.items():
        try:
            cur = conn.cursor().execute(query)
        except pyodbc.ProgrammingError as e:  # the wb tables don't exist until the write-back load has run
            if name != "savedDecisions":
                raise
            print(f"{name}: not available ({e.args[0]})")
            data[name] = []
            continue
        cols = [c[0] for c in cur.description]
        data[name] = [dict(zip(cols, map(plain, row))) for row in cur.fetchall()]
        print(f"{name}: {len(data[name])} rows")
    conn.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1])
