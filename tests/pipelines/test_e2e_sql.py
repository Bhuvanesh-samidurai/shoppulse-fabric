"""generator.e2e lakehouse checks are plain T-SQL on the SQL analytics endpoint (#52)."""
from __future__ import annotations

import pathlib
import re

import pytest

pytest.importorskip("pandas", reason="pip install -r generator/requirements.txt")

from generator.e2e import lakehouse_queries

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_every_query_takes_the_window_as_two_parameters():
    for silver in (False, True):
        for key, sql in lakehouse_queries(silver).items():
            assert sql.count("?") == 2, key
            assert sql.lstrip().upper().startswith("SELECT COUNT("), key


def test_silver_checks_only_with_flag():
    assert not any(k.startswith("silver_") for k in lakehouse_queries(False))
    assert {k for k in lakehouse_queries(True) if k.startswith("silver_")} == {
        "silver_orders", "silver_order_lines", "silver_status_differs", "silver_wms_movements", "silver_shipment_events"}


def test_queries_reference_contract_tables():
    for sql in lakehouse_queries(True).values():
        for db, table in re.findall(r"(?:(lh_\w+)\.)?dbo\.(\w+)", sql):
            layer = "silver" if db == "lh_silver" else "bronze"
            assert (ROOT / "contracts" / layer / f"{table}.yml").exists(), f"{layer}.{table}"


def test_e2e_does_not_import_deltalake():
    src = (ROOT / "generator" / "e2e.py").read_text(encoding="utf-8")
    assert "import deltalake" not in src
