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
USERS = ["nb_silver_ref", "nb_silver_master", "nb_silver_selftest"]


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


def _loads():
    for nb in ("nb_silver_ref", "nb_silver_master"):
        for table, key in re.findall(r'load_table\(ctx, "(\w+)",.*?(\[[^\]]*\])\),', _source(nb), flags=re.DOTALL):
            yield nb, table, ast.literal_eval(key)


def test_loads_match_contracts():
    loads = list(_loads())
    assert {t for _, t, _ in loads} == {"geography", "holiday", "customer", "product", "seller"}
    for nb, table, key in loads:
        contract = yaml.safe_load((ROOT / f"contracts/silver/{table}.yml").read_text(encoding="utf-8"))
        assert key == contract["primary_key"], f"{nb}: {table} key {key} != contract {contract['primary_key']}"
        assert f"build_{table}" in LIB.read_text(encoding="utf-8"), f"no build_{table} in nb_silver_lib"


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
