"""Micro-batch orchestration (#41): step order, skip logic inputs, schedule payload."""
from __future__ import annotations

import ast
import datetime as dt
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
NB = ROOT / "fabric" / "data" / "nb_silver_microbatch.Notebook" / "notebook-content.py"


def _const(name):
    for node in ast.parse(NB.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


def test_steps_run_in_dependency_order():
    steps = _const("INGEST") + _const("STEPS")
    order = ["nb_ingest_events", "nb_silver_ref", "nb_silver_master", "nb_silver_orders", "nb_silver_events",
             "nb_silver_review", "nb_gold_load_dims", "nb_gold_load_facts", "nb_gold_load_wb"]
    assert steps == order


def test_write_back_changes_trigger_a_batch():
    """A write-back alone (no new shop or event rows) must still reach Gold: wb_* tables are in change detection."""
    assert {"wb_reorder_policy", "wb_forecast_override", "wb_delivery_flag"} <= set(_const("BRONZE_TABLES"))


def test_every_step_is_a_notebook_in_the_repo():
    for n in _const("INGEST") + _const("STEPS"):
        assert (ROOT / "fabric" / "data" / f"{n}.Notebook").is_dir() or n == "nb_silver_review", n


def test_change_detection_covers_every_bronze_source_of_silver():
    import yaml

    sources = set()
    for p in (ROOT / "contracts" / "silver").glob("*.yml"):
        src = yaml.safe_load(p.read_text(encoding="utf-8"))["source"]
        sources |= {w.split(".", 1)[1].split()[0] for w in src.split() if w.startswith("bronze.")}
    assert sources <= set(_const("BRONZE_TABLES")), sources - set(_const("BRONZE_TABLES"))


def test_schedule_body_has_end_time_and_interval():
    from generator.schedule import schedule_body

    b = schedule_body(True, 15, 2, now=dt.datetime(2026, 12, 3, 10, 0, 0))
    assert b["enabled"] is True
    c = b["configuration"]
    assert (c["type"], c["interval"], c["localTimeZoneId"]) == ("Cron", 15, "UTC")
    assert (c["startDateTime"], c["endDateTime"]) == ("2026-12-03T10:00:00Z", "2026-12-03T12:00:00Z")
