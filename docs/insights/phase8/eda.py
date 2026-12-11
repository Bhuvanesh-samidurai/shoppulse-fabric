"""Phase 8 EDA (issue #88): aggregate Test Gold over the SQL endpoint and draw SVG charts. Read-only, no Spark.

    python docs/insights/phase8/eda.py infra/secrets/sp-agent-ds.env

Standard library plus pyodbc, requests and azure-identity (Smart App Control blocks pandas on the laptop).
"""
import pathlib
import struct
import sys

import pyodbc
import requests
from azure.identity import ClientSecretCredential

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "infra" / "ci"))
from deploy import load_secrets

API = "https://api.fabric.microsoft.com/v1"


def connect(secrets_file):
    s = load_secrets(secrets_file)
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}

    def find(path, name):
        return next(i for i in requests.get(f"{API}/{path}", headers=h, timeout=60).json()["value"]
                    if i["displayName"] == name)

    ws = find("workspaces", "shoppulse-data-test")
    lh = find(f"workspaces/{ws['id']}/lakehouses", "lh_gold")
    t = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    server = lh["properties"]["sqlEndpointProperties"]["connectionString"]
    return pyodbc.connect(f"Driver={{ODBC Driver 18 for SQL Server}};Server={server};Database=lh_gold;Encrypt=yes",
                          attrs_before={1256: struct.pack(f"<I{len(t)}s", len(t), t)}).cursor()


def bars(name, title, rows, fmt):
    """Horizontal bar chart, one series. rows = [(label, value)]."""
    top = max(v for _, v in rows) or 1
    height = 40 + 22 * len(rows)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="{height}" font-family="sans-serif" font-size="12">',
           f'<rect width="640" height="{height}" fill="#fff"/><text x="8" y="20" font-size="14" font-weight="bold">{title}</text>']
    for i, (label, v) in enumerate(rows):
        y = 34 + 22 * i
        w = 400 * v / top
        svg.append(f'<text x="170" y="{y + 12}" text-anchor="end">{label}</text>'
                   f'<rect x="178" y="{y}" width="{w:.1f}" height="16" fill="#0072B2"/>'
                   f'<text x="{184 + w:.1f}" y="{y + 12}">{fmt.format(v)}</text>')
    (OUT / f"{name}.svg").write_text("\n".join(svg + ["</svg>"]) + "\n", encoding="utf-8", newline="\n")


DELIVERED = """from dbo.fact_delivery f join dbo.dim_carrier c on c.carrier_key = f.carrier_key
join dbo.dim_warehouse w on w.warehouse_key = f.warehouse_key
join dbo.dim_geography g on g.geography_key = f.ship_to_geography_key where f.delivered_ts is not null"""
LATE = "avg(case when f.is_on_time = 0 then 100.0 else 0 end)"
HANDLING = "floor(case when datediff(hour, f.purchase_ts, f.shipped_ts) >= 240 then 10 else datediff(hour, f.purchase_ts, f.shipped_ts) / 24.0 end)"


def main():
    c = connect(sys.argv[1])

    def run(name, title, sql, fmt):
        rows = [(str(r[0]), float(r[1])) for r in c.execute(sql).fetchall()]
        bars(name, title, rows, fmt)
        print(name, rows)

    for name, key, label in [("late_by_carrier", "c.carrier_code", "carrier"), ("late_by_warehouse", "w.warehouse_code", "warehouse"),
                             ("late_by_region", "g.region_code", "Bundesland"), ("late_by_month", "f.purchase_date_key / 100", "purchase month")]:
        # months and carriers with under 100 deliveries are noise
        run(name, f"Late deliveries (%) by {label}",
            f"select {key}, {LATE} {DELIVERED} group by {key} having count(*) >= 100 order by 1", "{:.1f}%")
    run("late_by_handling_days", "Late deliveries (%) by days from purchase to handover (10 = 10+)",
        f"select {HANDLING}, {LATE} {DELIVERED} and f.shipped_ts >= f.purchase_ts group by {HANDLING} order by 1", "{:.1f}%")
    run("lines_by_week", "Order lines by ISO week",
        "select d.year * 100 + d.iso_week, count(*) from dbo.fact_order_line f join dbo.dim_date d on d.date_key = f.order_date_key "
        "where f.order_date_key >= 20260803 group by d.year * 100 + d.iso_week order by 1", "{:.0f}")
    run("lines_by_category", "Order lines by category (top 10)",
        "select top 10 p.category_en, count(*) from dbo.fact_order_line f join dbo.dim_product p on p.product_key = f.product_key "
        "group by p.category_en order by 2 desc", "{:.0f}")


if __name__ == "__main__":
    main()
