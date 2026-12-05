"""Generate fabric/bi/sm_shoppulse.SemanticModel (TMDL, Direct Lake) from contracts/gold/*.yml (#72, #73, #77).

Run from the repo root:  python fabric/bi/tools/gen_model.py   (edit this file and measures.py, not the TMDL)
"""
import json
import pathlib
import shutil
import sys
import uuid

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from measures import render

OUT = ROOT / "fabric" / "bi" / "sm_shoppulse.SemanticModel"
DEV_WS, DEV_LH = "17e02724-7af2-4e0e-8cb3-1dde9b78afe5", "a7eac99b-e8eb-421f-a1e5-3b094fff777c"  # swapped per env by fabric/bi/parameter.yml
T = "\t"
TABLES = {"dim_customer": "Customer", "dim_product": "Product", "dim_seller": "Seller", "dim_warehouse": "Warehouse",
          "dim_carrier": "Carrier", "dim_geography": "Geography", "dim_date": "Date", "dim_time": "Time",
          "fact_order_line": "Order Line", "fact_payment": "Payment", "fact_delivery": "Delivery",
          "fact_stock_snapshot": "Stock Snapshot", "fact_review": "Review", "fact_return": "Return"}
TYPES = {"int": "int64", "bigint": "int64", "tinyint": "int64", "double": "double", "string": "string",
         "date": "dateTime", "timestamp": "dateTime", "boolean": "boolean"}
WORDS = {"id": "ID", "ts": "Time", "vat": "VAT", "de": "DE", "en": "EN", "iso": "ISO", "otif": "OTIF", "qty": "Qty",
         "lat": "Latitude", "lon": "Longitude", "cm3": "cm3", "g": "g", "q4": "Q4"}
HIDE_ALWAYS = {"_updated_at", "_run_id", "row_hash", "valid_to", "is_current", "customer_pseudo_id"}
FACT_VISIBLE_NUM = {"item_no", "payment_seq", "installments", "score"}
GEO_CATEGORY = {"city": "City", "lat": "Latitude", "lon": "Longitude", "postal_code": "PostalCode", "region_name": "StateOrProvince"}
SORT_BY = {("dim_date", "month_name"): "month", ("dim_date", "day_name"): "day_of_week"}


def friendly(col):
    return " ".join(WORDS.get(w, w.capitalize()) for w in col.strip("_").split("_"))


def q(name):
    return f"'{name}'" if any(c in name for c in " .=:'-%") else name


def fmt(ctype, col):
    if ctype.startswith("decimal"):
        return "#,0.00"
    if ctype in ("int", "bigint", "tinyint"):
        return "0"
    if ctype == "double":
        return "#,0.00"
    if ctype == "date":
        return "yyyy-mm-dd"
    if ctype == "timestamp":
        return "yyyy-mm-dd hh:nn"
    return None


def table_tmdl(c):
    src = c["table"].split(".")[1]
    name = TABLES[src]
    fact = src.startswith("fact_")
    lines = [f"table {q(name)}"]
    if src == "dim_date":
        lines.append(f"{T}dataCategory: Time")
    lines.append("")
    for col in c["columns"]:
        n, ctype = col["name"], col["type"]
        dtype = "decimal" if ctype.startswith("decimal") else TYPES[ctype]
        hidden = n in HIDE_ALWAYS or n.endswith("_key") or (fact and ctype in ("int", "bigint", "double") and n not in FACT_VISIBLE_NUM) \
            or (fact and ctype.startswith("decimal")) or n in ("valid_from",)
        if col.get("description"):
            lines.append(f"{T}/// {col['description']}")
        lines.append(f"{T}column {q(friendly(n))}")
        lines.append(f"{T}{T}dataType: {dtype}")
        f = fmt(ctype, n)
        if f:
            lines.append(f"{T}{T}formatString: {f}")
        if src == "dim_date" and n == "date" or not fact and n in (c.get("primary_key") or []) and src != "dim_date":
            lines.append(f"{T}{T}isKey")
        if hidden:
            lines.append(f"{T}{T}isHidden")
        if src == "dim_geography" and n in GEO_CATEGORY:
            lines.append(f"{T}{T}dataCategory: {GEO_CATEGORY[n]}")
        lines.append(f"{T}{T}summarizeBy: none")
        if (src, n) in SORT_BY:
            lines.append(f"{T}{T}sortByColumn: {q(friendly(SORT_BY[(src, n)]))}")
        lines.append(f"{T}{T}sourceColumn: {n}")
        lines.append("")
    lines += [f"{T}partition {q(name)} = entity", f"{T}{T}mode: directLake", f"{T}{T}source",
              f"{T}{T}{T}entityName: {src}", f"{T}{T}{T}schemaName: dbo", f"{T}{T}{T}expressionSource: 'DirectLake - Gold'", ""]
    return "\n".join(lines)


def relationships(contracts):
    out = []
    for c in contracts:
        src = c["table"].split(".")[1]
        if not src.startswith("fact_"):
            continue  # no dim-to-dim (snowflake) relationships: they would make ambiguous filter paths
        for fk in c.get("foreign_keys", []):
            _, rtab, rcol = fk["ref"].split(".")
            inactive = src == "fact_delivery" and fk["column"] in ("promised_date_key", "delivered_date_key")
            out.append(f"relationship '{TABLES[src]} {friendly(fk['column'])} to {TABLES[rtab]}'")
            if inactive:
                out.append(f"{T}isActive: false")
            out.append(f"{T}fromColumn: {q(TABLES[src])}.{q(friendly(fk['column']))}")
            out.append(f"{T}toColumn: {q(TABLES[rtab])}.{q(friendly(rcol))}")
            out.append("")
    return "\n".join(out)


def write_roles(d):
    """RLS (#73): one static role per Bundesland filtering Customer[Region Code], plus 'All regions'.
    Facts follow through their customer_key; Stock Snapshot has no customer and stays visible (warehouse data)."""
    sys.path.insert(0, str(ROOT))
    from generator.geography import REGIONS

    (d / "roles").mkdir(exist_ok=True)
    names = []
    for code, (region_name, _, _) in sorted(REGIONS.items()):
        name = f"Region {code}"
        names.append(name)
        (d / "roles" / f"{name}.tmdl").write_text(
            f"/// Regional manager for {region_name}: customers, orders, deliveries, payments, returns and reviews of {code} only\n"
            f"role '{name}'\n{T}modelPermission: read\n\n{T}tablePermission Customer = [Region Code] = \"{code}\"\n",
            encoding="utf-8", newline="\n")
    names.append("All regions")
    (d / "roles" / "All regions.tmdl").write_text(
        f"/// Headquarters: every Bundesland\nrole 'All regions'\n{T}modelPermission: read\n", encoding="utf-8", newline="\n")
    m = d / "model.tmdl"
    m.write_text(m.read_text(encoding="utf-8") + "".join(f"ref role '{n}'\n" for n in names), encoding="utf-8", newline="\n")


MEASURES = render()
DEV_SILVER = "20538a9f-7e14-44c1-8745-43b4500026f9"  # lh_silver in shoppulse-data-dev, swapped per env by fabric/bi/parameter.yml


def run_log_tmdl():
    """Silver ops.run_log for the Ops monitoring page (#77): Direct Lake from lh_silver, no relationships (visible to every role)."""
    c = yaml.safe_load((ROOT / "contracts" / "ops" / "run_log.yml").read_text(encoding="utf-8"))
    lines = ["/// One row per load run and target table (Silver ops.run_log): status, rows, watermark, error", "table 'Run Log'", ""]
    for col in c["columns"]:
        n, ctype = col["name"], col["type"]
        if col.get("description"):
            lines.append(f"{T}/// {col['description']}")
        lines += [f"{T}column {q(friendly(n))}", f"{T}{T}dataType: {TYPES[ctype]}"]
        if fmt(ctype, n):
            lines.append(f"{T}{T}formatString: {'yyyy-mm-dd hh:nn:ss' if ctype == 'timestamp' else fmt(ctype, n)}")
        lines += [f"{T}{T}summarizeBy: none", f"{T}{T}sourceColumn: {n}", ""]
    lines += [f"{T}partition 'Run Log' = entity", f"{T}{T}mode: directLake", f"{T}{T}source",
              f"{T}{T}{T}entityName: run_log", f"{T}{T}{T}schemaName: ops", f"{T}{T}{T}expressionSource: 'DirectLake - Silver'", ""]
    return "\n".join(lines)


def main():
    contracts = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "contracts" / "gold").glob("*.yml"))]
    contracts = [c for c in contracts if c["table"].split(".")[1] in TABLES]
    logical = None
    if (OUT / ".platform").exists():
        logical = json.loads((OUT / ".platform").read_text())["config"]["logicalId"]
        shutil.rmtree(OUT)
    (OUT / "definition" / "tables").mkdir(parents=True)
    (OUT / ".platform").write_text(json.dumps({"$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": "sm_shoppulse", "description": "ShopPulse Direct Lake model on Gold (#72). Owner: BI."},
        "config": {"version": "2.0", "logicalId": logical or str(uuid.uuid4())}}, indent=2) + "\n")
    (OUT / "definition.pbism").write_text(json.dumps({"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.2", "settings": {"qnaEnabled": True}}, indent=2) + "\n")
    d = OUT / "definition"
    (d / "database.tmdl").write_text(f"database sm_shoppulse\n{T}compatibilityLevel: 1702\n", newline="\n")
    refs = "\n".join(f"ref table {q(TABLES[c['table'].split('.')[1]])}" for c in contracts) + "\nref table 'Run Log'\nref table _Measures\n"
    (d / "model.tmdl").write_text(f"model Model\n{T}culture: en-US\n{T}defaultPowerBIDataSourceVersion: powerBI_V3\n{T}sourceQueryCulture: en-US\n"
                                  f"{T}discourageImplicitMeasures\n\n{refs}", newline="\n")
    (d / "expressions.tmdl").write_text(
        "/// Direct Lake source: Gold lakehouse of shoppulse-data-dev; fabric/bi/parameter.yml swaps it per environment\n"
        "expression 'DirectLake - Gold' =\n"
        f"{T}{T}let\n{T}{T}    Source = AzureStorage.DataLake(\"https://onelake.dfs.fabric.microsoft.com/{DEV_WS}/{DEV_LH}\", [HierarchicalNavigation=true])\n{T}{T}in\n{T}{T}    Source\n"
        "\n/// Direct Lake source: Silver lakehouse of shoppulse-data-dev (ops.run_log only); swapped per environment like Gold\n"
        "expression 'DirectLake - Silver' =\n"
        f"{T}{T}let\n{T}{T}    Source = AzureStorage.DataLake(\"https://onelake.dfs.fabric.microsoft.com/{DEV_WS}/{DEV_SILVER}\", [HierarchicalNavigation=true])\n{T}{T}in\n{T}{T}    Source\n", newline="\n")
    (d / "tables" / "Run Log.tmdl").write_text(run_log_tmdl(), encoding="utf-8", newline="\n")
    for c in contracts:
        name = TABLES[c["table"].split(".")[1]]
        (d / "tables" / f"{name}.tmdl").write_text(table_tmdl(c), encoding="utf-8", newline="\n")
    (d / "tables" / "_Measures.tmdl").write_text(MEASURES, encoding="utf-8", newline="\n")
    (d / "relationships.tmdl").write_text(relationships(contracts), encoding="utf-8", newline="\n")
    write_roles(d)
    print("written", sorted(p.name for p in (d / "tables").iterdir()))


if __name__ == "__main__":
    main()
