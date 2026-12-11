"""Training-data guards in nb_ml_delivery_train and nb_ml_demand_train (#136)."""
import ast
from pathlib import Path

import pandas as pd
import pytest

DATA = Path(__file__).parents[2] / "fabric/data"


def _load(nb, consts):
    """Exec the guard function (and the named constants) from a notebook source, without Spark or MLflow."""
    src = (DATA / nb / "notebook-content.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name == "check_training_data")
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in consts)]
    ns = {"pd": pd}
    exec(compile(ast.Module(body=keep, type_ignores=[]), nb, "exec"), ns)  # noqa: S102 - our own notebook source
    return ns["check_training_data"]


delivery = _load("nb_ml_delivery_train.Notebook", {"MIN_ROWS", "MIN_LATE"})
demand = _load("nb_ml_demand_train.Notebook", {"MIN_ROWS"})


def test_delivery_empty_set():
    with pytest.raises(ValueError, match=r"insufficient training data: all.*rows=0, late=0"):
        delivery(pd.DataFrame({"late": pd.Series([], dtype=int)}), "all")


def test_delivery_one_class_set():
    with pytest.raises(ValueError, match=r"insufficient training data.*on_time=0.*one class"):
        delivery(pd.DataFrame({"late": [1] * 500}), "purchase")
    with pytest.raises(ValueError, match=r"insufficient training data.*late=0"):
        delivery(pd.DataFrame({"late": [0] * 500}), "purchase")


def test_delivery_too_few_late():
    with pytest.raises(ValueError, match=r"late rows 1 < 20"):
        delivery(pd.DataFrame({"late": [1] + [0] * 499}), "purchase")


def test_delivery_enough_data_passes():
    delivery(pd.DataFrame({"late": [1] * 50 + [0] * 450}), "purchase")


def _demand_frame(n_days):
    days = pd.date_range("2025-01-01", periods=n_days)
    rows = [(d + pd.Timedelta(days=1), d, 3.0) for d in days for _ in range(10)]
    return pd.DataFrame(rows, columns=["target_date", "origin_date", "y"])


def test_demand_empty_set():
    empty = pd.DataFrame({"target_date": pd.to_datetime([]), "origin_date": pd.to_datetime([]), "y": []})
    with pytest.raises(ValueError, match=r"insufficient training data: demand_forecast: rows=0"):
        demand(empty, pd.Timestamp("2025-03-01"), [28, 21, 14])


def test_demand_all_zero_target():
    df = _demand_frame(60).assign(y=0.0)
    with pytest.raises(ValueError, match="no positive demand"):
        demand(df, df["origin_date"].max(), [28, 21, 14])


def test_demand_enough_data_passes():
    df = _demand_frame(120)
    demand(df, df["origin_date"].max(), [28, 21, 14])
