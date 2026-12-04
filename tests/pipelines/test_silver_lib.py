"""Static checks for the Silver load notebooks (#35). No Spark needed.

The Spark behaviour (quarantine, idempotency, SCD-free MERGE, pseudonym) is tested inside Fabric by
nb_silver_selftest; see test_silver_fabric.py.
"""
from __future__ import annotations

import ast
import json
import pathlib
import re

import yaml

from generator.geography import REGIONS

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "fabric" / "data"
LIB = DATA / "nb_silver_lib.Notebook" / "notebook-content.py"
USERS = ["nb_silver_ref", "nb_silver_master", "nb_silver_orders", "nb_silver_events", "nb_silver_selftest",
         "nb_gold_load_dims", "nb_gold_load_facts", "nb_silver_review"]


def _source(nb: str) -> str:
    return (DATA / f"{nb}.Notebook" / "notebook-content.py").read_text(encoding="utf-8")


def _lib_constant(name: str):
    tree = ast.parse(LIB.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in nb_silver_lib")


def test_lib_is_plain_python():
    ast.parse(LIB.read_text(encoding="utf-8"))


def test_macro_region_matches_generator():
    assert _lib_constant("MACRO_REGION") == {code: macro for code, (_, macro, _) in REGIONS.items()}


def test_macro_region_values_match_contract():
    contract = yaml.safe_load((ROOT / "contracts/silver/geography.yml").read_text(encoding="utf-8"))
    col = next(c for c in contract["columns"] if c["name"] == "macro_region")
    allowed = {v.strip() for v in col["description"].split("|")}
    assert set(_lib_constant("MACRO_REGION").values()) == allowed


def test_notebooks_include_lib_first():
    for nb in USERS:
        src = _source(nb)
        # Fabric only resolves a literal `%run <notebook>` line (IPython's run_line_magic looks for a local file).
        # Everything else must be valid Python.
        ast.parse("\n".join("" if line.startswith("%run ") else line for line in src.splitlines()))
        cells = [c.strip() for c in re.split(r"^# CELL \*+$", src, flags=re.MULTILINE)[1:]]
        assert cells[0].splitlines()[0] == "%run nb_silver_lib", nb


LOADERS = ["nb_silver_ref", "nb_silver_master", "nb_silver_orders", "nb_silver_events", "nb_silver_review"]


def _contract(table):
    return yaml.safe_load((ROOT / f"contracts/silver/{table}.yml").read_text(encoding="utf-8"))


def _loads():
    for nb in LOADERS:
        for table, key in re.findall(r'load_table\(ctx, "(\w+)",.*?(\[[^\]]*\])\)(?:,|$)', _source(nb), flags=re.DOTALL | re.MULTILINE):
            yield nb, table, ast.literal_eval(key)


def _incremental_loads():
    pattern = r'load_incremental\(ctx, "(\w+)", "(\w+)",.*?(\[[^\]]*\]), (\[[^\]]*\])\),'
    for nb in LOADERS:
        for table, source, key, merge_on in re.findall(pattern, _source(nb), flags=re.DOTALL):
            yield nb, table, source, ast.literal_eval(key), ast.literal_eval(merge_on)


def test_loads_match_contracts():
    loads = list(_loads())
    assert {t for _, t, _ in loads} == {"geography", "holiday", "customer", "product", "seller",
                                        "sales_order", "order_line", "payment", "review"}
    for nb, table, key in loads:
        contract = _contract(table)
        assert key == contract["primary_key"], f"{nb}: {table} key {key} != contract {contract['primary_key']}"
        assert f"build_{table}" in LIB.read_text(encoding="utf-8"), f"no build_{table} in nb_silver_lib"


def test_incremental_loads_match_contracts():
    loads = list(_incremental_loads())
    assert {t for _, t, *_ in loads} == {"wms_movement", "shipment_event"}
    for nb, table, source, key, merge_on in loads:
        contract = _contract(table)
        assert key == contract["primary_key"], f"{nb}: {table}"
        assert merge_on == key + contract["partition_by"], f"{nb}: {table} MERGE should prune on the partition column"
        assert contract["source"] == f"bronze.{source}", f"{nb}: {table} reads {source}, contract says {contract['source']}"


def test_movement_signs_cover_bronze_event_types():
    contract = yaml.safe_load((ROOT / "contracts/bronze/wms_event.yml").read_text(encoding="utf-8"))
    desc = next(c for c in contract["columns"] if c["name"] == "event_type")["description"]
    signs = _lib_constant("MOVEMENT_SIGN")
    assert set(signs) == {v.strip() for v in desc.split("|")}
    assert signs["GOODS_RECEIPT"] == signs["RETURN_RECEIPT"] == 1 and signs["PICK"] == -1


def test_pii_not_selected_into_silver():
    """customer_unique_id is only used inside sha2(); it never becomes a Silver column."""
    lib = LIB.read_text(encoding="utf-8")
    uses = re.findall(r'.*customer_unique_id.*', lib.split("def build_customer", 1)[1].split("def build_product", 1)[0])
    assert uses and all("sha2" in u for u in uses)


def test_platform_files():
    ids = {}
    for p in DATA.glob("*/.platform"):
        meta = json.loads(p.read_text(encoding="utf-8"))
        ids.setdefault(meta["config"]["logicalId"], []).append(p.parent.name)
    assert all(len(v) == 1 for v in ids.values()), {k: v for k, v in ids.items() if len(v) > 1}
    for nb in ["nb_silver_lib", *USERS]:
        meta = json.loads((DATA / f"{nb}.Notebook/.platform").read_text(encoding="utf-8"))
        assert meta["metadata"]["displayName"] == nb


def _gold_contract(table):
    return yaml.safe_load((ROOT / f"contracts/gold/{table}.yml").read_text(encoding="utf-8"))


def test_gold_dims_match_contracts():
    src = _source("nb_gold_load_dims")
    scd1 = re.findall(r'scd1\("(\w+)",.*?(\[[^\]]*\]), "(\w+)"\),', src, flags=re.DOTALL)
    scd2 = re.findall(r'load_scd2\(ctx, "(\w+)",.*?"(\w+)", "(\w+)", (\w+)\)', src, flags=re.DOTALL)
    assert {t for t, *_ in scd1} == {"dim_geography", "dim_seller", "dim_warehouse", "dim_carrier"}
    assert {t for t, *_ in scd2} == {"dim_customer", "dim_product"}
    for table, key, sk in scd1:
        c = _gold_contract(table)
        assert c["scd"] == "1" and ast.literal_eval(key) == c["business_key"] and [sk] == c["primary_key"], table
    for table, bk, sk, tracked_name in scd2:
        c = _gold_contract(table)
        assert c["scd"] == "2" and [bk] == c["business_key"] and [sk] == c["primary_key"], table
        cols = {col["name"] for col in c["columns"]}
        assert set(_lib_constant(tracked_name)) <= cols, f"{table}: tracked columns not in contract"


def test_gold_dims_have_unknown_member_and_no_pii():
    lib = LIB.read_text(encoding="utf-8")
    gold_part = lib.split("# Gold dimensions (#39).", 1)[1]
    for table in ("dim_geography", "dim_seller", "dim_warehouse", "dim_carrier", "dim_customer", "dim_product"):
        c = _gold_contract(table)
        assert c.get("unknown_member") is True, table
        assert not [col["name"] for col in c["columns"] if col.get("pii")], table
    assert "customer_unique_id" not in gold_part
    # SCD2 versions are cast to exactly the target table's columns, so no Silver-only column reaches Gold
    assert '.select("_chg", *[F.col(c).cast(schema[c].dataType).alias(c) for c in cols])' in gold_part


def test_gold_facts_match_contracts():
    src = _source("nb_gold_load_facts")
    loads = re.findall(r'fact\("(\w+)",.*?(\[[^\]]*\])\),', src, flags=re.DOTALL)
    assert {t for t, _ in loads} == {"fact_order_line", "fact_payment", "fact_delivery", "fact_return", "fact_stock_snapshot",
                                     "fact_review"}
    for table, key in loads:
        c = _gold_contract(table)
        assert ast.literal_eval(key) == c["business_key"], table
        assert f"build_{table}" in LIB.read_text(encoding="utf-8"), table

def test_llm_topics_and_sentiments_match_contract():
    desc = {c["name"]: c.get("description", "") for c in _contract("review")["columns"]}
    assert set(_lib_constant("REVIEW_TOPICS")) == {v.strip() for v in desc["topic"].split("|")}
    assert set(_lib_constant("SENTIMENTS")) == {v.strip() for v in desc["sentiment_label"].split("|")}


def test_fact_review_has_no_free_text():
    part = LIB.read_text(encoding="utf-8").split("def build_fact_review", 1)[1]
    assert "comment_en" not in part and "message" not in part and "title" not in part