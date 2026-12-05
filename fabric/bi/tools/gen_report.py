"""Generate fabric/bi/rpt_shoppulse.Report (PBIR, 4 pages on sm_shoppulse, issue #74).

Run from the repo root:  python fabric/bi/tools/gen_report.py
Needs the PBIR CLI (npm install -g @microsoft/powerbi-report-authoring-cli) for the scaffold and validation.
Ids are derived from names (stable across runs). Edit this file, not the generated JSON.
"""
import hashlib
import json
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[3]
BI = ROOT / "fabric" / "bi"
REPORT = BI / "rpt_shoppulse.Report"
CLI = shutil.which("powerbi-report-author") or "powerbi-report-author"
VC = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.9.0/schema.json"
PAGE = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json"
M = "_Measures"
# Okabe-Ito: distinguishable with the common colour-vision deficiencies
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]


def hid(*parts, n=20):
    return hashlib.sha1("/".join(parts).encode()).hexdigest()[:n]


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


def s(text):
    return lit("'" + text.replace("'", "''") + "'")


def measure(name, table=M):
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def column(table, name):
    return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def agg(table, name, fn, label):
    fns = {0: "Sum", 1: "Avg", 5: "CountNonNull"}
    return {"field": {"Aggregation": {"Expression": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
                                      "Function": fn}},
            "queryRef": f"{fns[fn]}({table}.{name})", "nativeQueryRef": label}


def container(title, alt, extra=None):
    vco = {"title": [{"properties": {"show": lit("true"), "text": s(title)}}],
           "general": [{"properties": {"altText": s(alt)}}]}
    vco.update(extra or {})
    return vco


def visual(page, key, vtype, pos, roles, title, alt, objects=None, sort=None, vco=None, sync=None):
    x, y, w, h = pos
    z = 1000 + 1000 * len(page["visuals"])
    v = {"visualType": vtype, "query": {"queryState": {r: {"projections": p} for r, p in roles.items()}},
         "visualContainerObjects": container(title, alt, vco)}
    if sort:
        v["query"]["sortDefinition"] = {"sort": [{"field": sort[0]["field"], "direction": sort[1]}], "isDefaultSort": False}
    if objects:
        v["objects"] = objects
    if sync:
        v["syncGroup"] = {"groupName": sync, "fieldChanges": True, "filterChanges": True}
    page["visuals"].append({"$schema": VC, "name": hid(page["name"], key),
                            "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z}, "visual": v})


def slicers(page):
    """Same three filters on every page, synced: date range, warehouse, carrier."""
    pad = {"padding": [{"properties": {k: lit("8D") for k in ("top", "bottom", "left", "right")}}]}
    for key, pos, col, mode, label in [
        ("s-date", (16, 8, 300, 80), ("Date", "Date"), "Between", "Date range"),
        ("s-wh", (332, 8, 220, 80), ("Warehouse", "Warehouse Name"), "Dropdown", "Warehouse"),
        ("s-car", (568, 8, 220, 80), ("Carrier", "Carrier Name"), "Dropdown", "Carrier"),
    ]:
        visual(page, key, "slicer", pos, {"Values": [column(*col)]}, label, f"Filter: {label.lower()}, applies to every page",
               objects={"data": [{"properties": {"mode": s(mode)}}],
                        "header": [{"properties": {"show": lit("true"), "text": s(label)}}]},
               vco={**pad, "title": [{"properties": {"show": lit("false")}}]}, sync=key)


def kpis(page, names, alt):
    visual(page, "kpis", "cardVisual", (16, 96, 1248, 128), {"Data": [measure(n) for n in names]}, "Key figures", alt,
           objects={"outline": [{"properties": {"show": lit("false")}, "selector": {"id": "default"}}]})


def new_page(display):
    return {"name": hid("page", display), "displayName": display, "visuals": []}


def pages():
    out = []

    p = new_page("Executive overview")
    slicers(p)
    kpis(p, ["GMV Net", "GMV Gross", "Orders", "OTIF %", "Return Rate"],
         "GMV net and gross in EUR, number of orders, OTIF rate and return rate for the selected period")
    visual(p, "gmv-trend", "lineChart", (16, 240, 616, 228), {"Category": [column("Date", "Date")], "Y": [measure("GMV Net")]},
           "GMV net by day", "Line chart of daily net merchandise value in EUR")
    visual(p, "ret-trend", "lineChart", (16, 480, 616, 228), {"Category": [column("Date", "Date")], "Y": [measure("Return Rate")]},
           "Return rate by day", "Line chart of returned items per order line by day")
    top = measure("GMV Net")
    visual(p, "top-cat", "clusteredBarChart", (648, 240, 616, 468), {"Category": [column("Product", "Category EN")], "Y": [top]},
           "Top categories by GMV net", "Bar chart of product categories ranked by net merchandise value", sort=(top, "Descending"))
    out.append(p)

    p = new_page("Fulfilment and warehouse")
    slicers(p)
    kpis(p, ["Avg Pick-to-Ship Hours", "OTIF %", "In-Full %", "Stock On Hand", "Stock Coverage Days"],
         "Average pick-to-ship hours, OTIF and in-full rates, units on hand and stock coverage in days")
    cnt = agg("Delivery", "Order ID", 5, "Orders")
    visual(p, "status", "clusteredColumnChart", (16, 240, 616, 228), {"Category": [column("Delivery", "Delivery Status")], "Y": [cnt]},
           "Orders by delivery status", "Column chart of orders per delivery status, open orders are those not yet delivered",
           sort=(cnt, "Descending"))
    visual(p, "otif-wh", "clusteredColumnChart", (16, 480, 616, 228),
           {"Category": [column("Warehouse", "Warehouse Name")], "Y": [measure("OTIF %")]},
           "OTIF % by warehouse", "Column chart of on-time-in-full rate per warehouse")
    visual(p, "cover-wh", "clusteredBarChart", (648, 240, 616, 228),
           {"Category": [column("Warehouse", "Warehouse Name")], "Y": [measure("Stock Coverage Days")]},
           "Stock coverage days by warehouse", "Bar chart of days the stock on hand lasts at the recent pick rate, per warehouse")
    visual(p, "p2s-wh", "clusteredBarChart", (648, 480, 616, 228),
           {"Category": [column("Warehouse", "Warehouse Name")], "Y": [measure("Avg Pick-to-Ship Hours")]},
           "Pick-to-ship hours by warehouse", "Bar chart of average hours from first pick to carrier handover, per warehouse")
    out.append(p)

    p = new_page("Carrier performance")
    slicers(p)
    visual(p, "map", "azureMap", (16, 96, 616, 612),
           {"Category": [column("Geography", "Region Name")],
            "Y": [agg("Geography", "Latitude", 1, "Average of Latitude")],
            "X": [agg("Geography", "Longitude", 1, "Average of Longitude")],
            "Size": [measure("Orders Delivered")],
            "Tooltips": [measure("On-Time %"), measure("Avg Days Late")]},
           "Deliveries by Bundesland", "Map of Germany, bubble size is delivered orders per Bundesland; tooltip shows on-time % and average days late",
           vco={"visualTooltip": [{"properties": {"show": lit("true")}}]})
    visual(p, "matrix", "pivotTable", (648, 96, 616, 300),
           {"Rows": [column("Geography", "Region Name")], "Columns": [column("Carrier", "Carrier Name")], "Values": [measure("On-Time %")]},
           "On-time % by Bundesland and carrier", "Matrix of on-time delivery rate with Bundesland in rows and carrier in columns",
           objects={"columnHeaders": [{"properties": {"columnAdjustment": s("growToFit"), "autoSizeColumnWidth": lit("true")}}]})
    visual(p, "ontime-car", "clusteredBarChart", (648, 408, 300, 300),
           {"Category": [column("Carrier", "Carrier Name")], "Y": [measure("On-Time %")]},
           "On-time % by carrier", "Bar chart of on-time delivery rate per carrier")
    visual(p, "late-car", "clusteredBarChart", (964, 408, 300, 300),
           {"Category": [column("Carrier", "Carrier Name")], "Y": [measure("Avg Days Late")]},
           "Avg days late by carrier", "Bar chart of average days past the promised date for late orders, per carrier")
    out.append(p)

    p = new_page("Customer voice")
    slicers(p)
    kpis(p, ["Reviews", "Avg Review Score", "Avg Sentiment", "Negative Review %"],
         "Number of reviews, average star score, average LLM sentiment and share of negative reviews")
    visual(p, "sent-trend", "lineChart", (16, 240, 616, 228), {"Category": [column("Date", "Date")], "Y": [measure("Avg Sentiment")]},
           "Sentiment by day", "Line chart of average review sentiment from -1 to 1 by review date")
    rv = measure("Reviews")
    visual(p, "topics", "clusteredBarChart", (648, 240, 616, 228), {"Category": [column("Review", "Topic")], "Y": [rv]},
           "Reviews by topic", "Bar chart of review counts per LLM-assigned topic", sort=(rv, "Descending"))
    visual(p, "scores", "clusteredColumnChart", (16, 480, 616, 228), {"Category": [column("Review", "Score")], "Y": [measure("Reviews")]},
           "Score distribution", "Column chart of review counts per star score from 1 to 5")
    visual(p, "labels", "donutChart", (648, 480, 616, 228), {"Category": [column("Review", "Sentiment Label")], "Y": [measure("Reviews")]},
           "Sentiment labels", "Donut chart of reviews by sentiment label: positive, neutral, negative")
    out.append(p)

    p = new_page("Ops monitoring")  # #77: Silver ops.run_log, times in UTC, no slicers (not related to the business dimensions)
    visual(p, "ops-kpis", "cardVisual", (16, 16, 1248, 128),
           {"Data": [measure(n) for n in ["Last Micro-batch", "Failed Runs 24h", "Micro-batch Minutes"]]}, "Pipeline health",
           "Status and start time of the latest micro-batch, failed runs in the last 24 hours and average micro-batch duration",
           objects={"outline": [{"properties": {"show": lit("false")}, "selector": {"id": "default"}}]})
    visual(p, "freshness", "pivotTable", (16, 160, 1248, 320),
           {"Rows": [column("Run Log", "Target Table")],
            "Values": [measure(n) for n in ["Last Success", "Minutes Since Success", "Freshness", "Last Rows In", "Last Rows Out",
                                            "Last Rows Quarantined", "Last Watermark", "Failed Runs 24h"]]},
           "Freshness per table (UTC)", "Matrix with one row per target table: last succeeded run, minutes since, Stale if older than 30 minutes, "
           "rows in, out and quarantined of that run, watermark and failed runs in the last 24 hours",
           objects={"columnHeaders": [{"properties": {"columnAdjustment": s("growToFit"), "autoSizeColumnWidth": lit("true")}}]})
    visual(p, "mb-trend", "lineChart", (16, 496, 1248, 212),
           {"Category": [column("Run Log", "Started At")], "Y": [measure("Micro-batch Minutes")]},
           "Micro-batch duration (minutes)", "Line chart of nb_silver_microbatch run duration in minutes by start time")
    out.append(p)
    return out


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main():
    logical = None
    if (REPORT / ".platform").exists():
        logical = json.loads((REPORT / ".platform").read_text(encoding="utf-8"))["config"]["logicalId"]
        shutil.rmtree(REPORT)
    subprocess.run([CLI, "scaffold", str(BI), "--name", "rpt_shoppulse", "--model-path", "../sm_shoppulse.SemanticModel", "--force"],
                   check=True, capture_output=True, shell=CLI.lower().endswith(".cmd"))
    (BI / "rpt_shoppulse.pbip").unlink(missing_ok=True)  # Desktop launcher; fabric-cicd only needs the .Report folder
    plat = json.loads((REPORT / ".platform").read_text(encoding="utf-8"))
    plat["metadata"]["description"] = "ShopPulse report v1 on sm_shoppulse (#74). Owner: BI."
    plat["config"]["logicalId"] = logical or "7c4f0e0a-1b2d-4c6e-9f74-2a5d1e0b7474"
    write_json(REPORT / ".platform", plat)

    rep = json.loads((REPORT / "definition" / "report.json").read_text(encoding="utf-8"))
    base = rep["themeCollection"]["baseTheme"]
    rep["themeCollection"]["customTheme"] = {"name": "ShopPulse.json", "reportVersionAtImport": base["reportVersionAtImport"],
                                             "type": "RegisteredResources"}
    rep["resourcePackages"].append({"name": "RegisteredResources", "type": "RegisteredResources",
                                    "items": [{"name": "ShopPulse.json", "path": "ShopPulse.json", "type": "CustomTheme"}]})
    write_json(REPORT / "definition" / "report.json", rep)
    write_json(REPORT / "StaticResources" / "RegisteredResources" / "ShopPulse.json",
               {"name": "ShopPulse.json", "dataColors": PALETTE, "good": "#009E73", "neutral": "#E69F00", "bad": "#D55E00"})

    pdir = REPORT / "definition" / "pages"
    for d in pdir.iterdir():
        if d.is_dir():
            shutil.rmtree(d)
    ps = pages()
    for p in ps:
        write_json(pdir / p["name"] / "page.json", {"$schema": PAGE, "name": p["name"], "displayName": p["displayName"],
                                                     "displayOption": "FitToPage", "height": 720, "width": 1280})
        for v in p["visuals"]:
            write_json(pdir / p["name"] / "visuals" / v["name"] / "visual.json", v)
    meta = json.loads((pdir / "pages.json").read_text(encoding="utf-8"))
    meta["pageOrder"] = [p["name"] for p in ps]
    meta["activePageName"] = ps[0]["name"]
    write_json(pdir / "pages.json", meta)
    r = subprocess.run([CLI, "validate", str(REPORT)], check=False, capture_output=True, text=True, shell=CLI.lower().endswith(".cmd"))
    print(r.stdout[:4000] or r.stderr[:2000])


if __name__ == "__main__":
    main()
