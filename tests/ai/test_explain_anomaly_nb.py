"""Static checks for nb_ai_explain_anomaly (#108)."""
from pathlib import Path

NB = (Path(__file__).parents[2] / "fabric/ai/nb_ai_explain_anomaly.Notebook/notebook-content.py").read_text(encoding="utf-8")


def test_parameter_cell_and_defaults():
    assert "# PARAMETERS CELL" in NB
    for p in ("anomaly_ts", "warehouse_code", "orders", "baseline", "score", "flag"):
        assert f"\n{p} = " in NB


def test_storm_guard_30_minutes_per_metric_and_warehouse():
    assert "SUPPRESS_MINUTES = 30" in NB
    assert '"metric"' in NB and '"warehouse_code"' in NB and "def suppressed" in NB


def test_template_fallback_and_kind_recorded():
    assert '"template"' in NB and "explanation_kind" in NB
    assert "except Exception" in NB  # AI rewrite must never block the alert


def test_exit_value_tells_the_pipeline_whether_to_send():
    assert 'notebookutils.notebook.exit(json.dumps({"send": send' in NB


def test_no_review_text_or_customer_columns():
    for bad in ("fact_review", "shop_review", "dim_customer", "customer_key", "comment_de"):
        assert bad not in NB
