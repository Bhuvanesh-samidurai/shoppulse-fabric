"""Daily scoring pipeline (#96): step order, retry and skip logic, pipeline wiring, schedule payload."""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "fabric" / "data"
NB = DATA / "nb_gold_load_scoring.Notebook" / "notebook-content.py"
PIPELINE = DATA / "pl_ml_scoring.DataPipeline"
CONSTANTS = {"STEPS", "OUTPUTS", "TIMEOUT_S", "RETRIES", "BACKOFF_S", "TRANSIENT"}


def _load():
    """Execute only the Spark-free parts of the notebook: imports (not notebookutils), constants, is_transient, run_steps."""
    def wanted(node):
        if isinstance(node, ast.Import):
            return all(a.name != "notebookutils" for a in node.names)
        if isinstance(node, ast.Assign):
            return any(getattr(t, "id", None) in CONSTANTS for t in node.targets)
        return isinstance(node, ast.FunctionDef) and node.name in ("is_transient", "run_steps")

    keep = [n for n in ast.parse(NB.read_text(encoding="utf-8")).body if wanted(n)]
    ns: dict = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(NB), "exec"), ns)  # noqa: S102 - our own repo file
    return ns


NS = _load()


def test_steps_run_in_dependency_order():
    steps = NS["STEPS"]
    assert steps == ["nb_ml_delivery_features", "nb_ml_delivery_score", "nb_ml_demand_features", "nb_ml_demand_score",
                     "nb_ml_reorder_run", "nb_ml_carrier_rank"]
    assert steps.index("nb_ml_demand_score") < steps.index("nb_ml_reorder_run")  # forecast before reorder
    assert steps.index("nb_ml_delivery_score") < steps.index("nb_ml_carrier_rank")  # delay before carrier
    for f, s in [("delivery_features", "delivery_score"), ("demand_features", "demand_score")]:
        assert steps.index(f"nb_ml_{f}") < steps.index(f"nb_ml_{s}")


def test_every_step_is_a_notebook_in_the_repo_and_has_an_output():
    for s in NS["STEPS"]:
        assert (DATA / f"{s}.Notebook" / "notebook-content.py").exists(), s
        assert s in NS["OUTPUTS"], s


def test_the_four_scoring_outputs_are_the_contract_tables():
    outs = {NS["OUTPUTS"][s] for s in ("nb_ml_delivery_score", "nb_ml_demand_score", "nb_ml_reorder_run", "nb_ml_carrier_rank")}
    assert outs == {"pred_delivery_delay", "pred_demand_forecast", "rec_reorder", "rec_carrier"}
    for t in outs:
        assert (ROOT / "contracts" / "gold" / f"{t}.yml").exists(), t


def _run(failures: dict[str, list[str]]):
    """Run the steps; failures[step] = list of error messages, one per attempt (then it succeeds)."""
    calls, logs, sleeps = [], [], []
    left = {k: list(v) for k, v in failures.items()}

    def run(step):
        calls.append(step)
        if left.get(step):
            raise RuntimeError(left[step].pop(0))

    result = NS["run_steps"](NS["STEPS"], run, lambda *a: logs.append(a), sleep=sleeps.append)
    return result, calls, logs, sleeps


def test_clean_run_logs_every_step_succeeded_once():
    result, calls, logs, sleeps = _run({})
    assert result == {"failed": None, "skipped": [], "retries": dict.fromkeys(NS["STEPS"], 0)}
    assert calls == NS["STEPS"] and not sleeps
    assert [(l[0], l[2], l[3]) for l in logs] == [(s, "succeeded", None) for s in NS["STEPS"]]


def test_failed_step_is_logged_and_later_steps_are_skipped():
    result, calls, logs, sleeps = _run({"nb_ml_demand_score": ["KeyError: 'category_code'"]})
    assert result["failed"] == "nb_ml_demand_score"
    assert result["skipped"] == ["nb_ml_reorder_run", "nb_ml_carrier_rank"]
    assert calls == NS["STEPS"][:4]  # nothing after the failure ran
    assert not sleeps  # a non-transient error is not retried
    assert [l[2] for l in logs] == ["succeeded"] * 3 + ["failed"]
    assert "KeyError" in logs[-1][3] and "nb_ml_reorder_run" in logs[-1][3]


def test_transient_error_is_retried_with_backoff_then_succeeds():
    result, calls, logs, sleeps = _run({"nb_ml_delivery_score": ["HTTP 429 Too Many Requests", "operation timed out"]})
    assert result["failed"] is None and result["retries"]["nb_ml_delivery_score"] == 2
    assert calls.count("nb_ml_delivery_score") == 3
    assert sleeps == [30, 60]
    assert logs[1][:3] == ("nb_ml_delivery_score", logs[1][1], "succeeded")


def test_transient_error_gives_up_after_three_retries():
    result, calls, logs, sleeps = _run({"nb_ml_carrier_rank": ["503 Service Unavailable"] * 5})
    assert result["failed"] == "nb_ml_carrier_rank" and result["skipped"] == []
    assert calls.count("nb_ml_carrier_rank") == 4  # first try + 3 retries
    assert sleeps == [30, 60, 120]
    assert logs[-1][2] == "failed"


@pytest.mark.parametrize("msg,expected", [
    ("HTTP 429 Too Many Requests", True), ("Livy session dead", True), ("read timed out", True),
    ("ValueError: no registered model", False), ("AnalysisException: Table not found", False), ("", False)])
def test_transient_classification(msg, expected):
    assert NS["is_transient"](msg) is expected


def test_pipeline_runs_the_scoring_notebook_with_no_hard_coded_ids():
    platform = json.loads((DATA / "nb_gold_load_scoring.Notebook" / ".platform").read_text(encoding="utf-8"))
    content = json.loads((PIPELINE / "pipeline-content.json").read_text(encoding="utf-8"))
    (act,) = content["properties"]["activities"]
    assert act["type"] == "TridentNotebook" and act["dependsOn"] == []
    assert act["typeProperties"]["notebookId"] == platform["config"]["logicalId"]  # logical id, resolved by fabric-cicd
    assert act["typeProperties"]["workspaceId"] == "00000000-0000-0000-0000-000000000000"  # = this workspace
    assert act["policy"]["retry"] == 0  # retries live in the notebook (transient errors only)
    assert json.loads((PIPELINE / ".platform").read_text(encoding="utf-8"))["metadata"]["type"] == "DataPipeline"


def test_daily_schedule_has_time_and_end():
    from generator.schedule import ITEMS, daily_body

    b = daily_body(True, "03:00", 1, now=dt.datetime(2026, 12, 11, 9, 0, 0))
    c = b["configuration"]
    assert b["enabled"] is True and (c["type"], c["times"], c["localTimeZoneId"]) == ("Daily", ["03:00"], "UTC")
    assert (c["startDateTime"], c["endDateTime"]) == ("2026-12-11T09:00:00Z", "2026-12-12T09:00:00Z")
    assert ITEMS["scoring"] == ("pl_ml_scoring", "DataPipeline", "Pipeline")
