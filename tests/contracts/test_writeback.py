"""Write-back access and contracts (owner: DE2, issue #165). Run: python -m pytest tests/contracts/test_writeback.py -q

No Fabric access needed. The procedures, the role and the bad/good calls are proven in the feature workspace
(see the PR); here we pin the parts that must not drift: parameter names the app sends, EXECUTE-only access,
the PII rule for the Gold copies, and the category names the app uses.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
SQL = (ROOT / "sql" / "03_writeback_procs.sql").read_text(encoding="utf-8")
FIXTURES = ROOT / "fabric" / "bi" / "app" / "packages" / "frontend" / "src" / "data" / "fixtures.json"

# What the app adapter sends (fabric/bi/app/.../writeback.ts), plus @changed_by from the signed-in user.
PROCS = {
    "usp_set_delivery_flag": ["order_id", "flag_type", "comment", "changed_by"],
    "usp_set_forecast_override": ["category_code", "warehouse_code", "week_start", "override_qty", "reason", "changed_by"],
    "usp_set_reorder_policy": ["warehouse_code", "material_id", "reorder_point", "safety_stock", "max_stock", "note", "changed_by"],
}
WB = {"reorder_policy": "wb_reorder_policy", "forecast_override": "wb_forecast_override", "delivery_flag": "wb_delivery_flag"}


def _contract(layer: str, name: str) -> dict:
    return yaml.safe_load((ROOT / "contracts" / layer / f"{name}.yml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("proc,params", PROCS.items())
def test_procedure_parameters_match_the_app(proc, params):
    m = re.search(rf"CREATE OR ALTER PROCEDURE wb\.{proc}\s+(.*?)\nAS\b", SQL, re.DOTALL)
    assert m, f"{proc} not found in sql/03_writeback_procs.sql"
    assert re.findall(r"@(\w+)", m.group(1)) == params


def test_writer_role_is_execute_only():
    grants = re.findall(r"^(GRANT|DENY)\s+(.+?)\s+ON\s+(.+?)\s+TO\s+(\w+)", SQL, re.MULTILINE)
    assert ("GRANT", "EXECUTE", "SCHEMA::wb", "wb_writer") in grants
    granted = {p.strip() for kind, perms, _, role in grants if kind == "GRANT" and role == "wb_writer" for p in perms.split(",")}
    assert granted == {"EXECUTE"}, f"wb_writer may only EXECUTE, got {granted}"
    assert not re.search(r"ALTER ROLE|sp_addrolemember|CREATE USER", SQL, re.IGNORECASE), "membership is added by hand (see PR), not in the script"


@pytest.mark.parametrize("table,gold", WB.items())
def test_gold_copy_has_no_changed_by_and_mirrors_bronze(table, gold):
    g, b = _contract("gold", gold), _contract("bronze", gold)
    gcols = [c["name"] for c in g["columns"] if not c["name"].startswith("_")]
    assert "changed_by" not in [c["name"] for c in g["columns"]]
    assert not any(c.get("pii") for c in g["columns"])
    expected = [("changed_at" if c["name"] == "valid_from" else c["name"]) for c in b["columns"] if c["name"] not in {"changed_by", "valid_to"}]
    assert gcols == expected, f"{gold}: Gold must be the Bronze columns minus changed_by and valid_to, valid_from as changed_at"
    assert g["primary_key"] == b["primary_key"] and g["source"] == f"bronze.{gold}"


@pytest.mark.skipif(not FIXTURES.exists(), reason="app fixtures arrive with the Fabric App (#161)")
def test_app_categories_are_known_categories():
    """wb.forecast_override.category_code must be a category_en value of the model (Product, Demand Forecast)."""
    sys.path.insert(0, str(ROOT))
    # CATEGORY_DE keys = category_en of ref_category_translation
    from generator.categories_de import CATEGORY_DE

    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    used = {r["category"] for r in data["forecast"]} | {r["category"] for r in data["reorder"]}
    known = set(CATEGORY_DE) | {"unknown"}  # Silver writes 'unknown' when a product has no category
    assert used, "fixtures have no categories"
    assert used <= known, f"app categories not in the Silver/Gold category list: {sorted(used - known)}"
