"""Write-back UDF (#166): unit tests with a fake `fabric.functions` and a fake SQL connection, plus static
checks of the Gold load against the Gold contracts. No Fabric, no Spark."""
from __future__ import annotations

import ast
import importlib.util
import json
import pathlib
import re
import sys
import types

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
UDF = ROOT / "fabric" / "data" / "udf_writeback.UserDataFunction"
LIB = ROOT / "fabric" / "data" / "nb_silver_lib.Notebook" / "notebook-content.py"
LOAD = ROOT / "fabric" / "data" / "nb_gold_load_wb.Notebook" / "notebook-content.py"
TABLES = ["reorder_policy", "forecast_override", "delivery_flag"]


class _Error(Exception):
    pass


def _fake_fabric():
    fn = types.ModuleType("fabric.functions")

    class UserDataFunctions:
        def function(self):
            return lambda f: f

        def connection(self, *a, **k):
            return lambda f: f

        def context(self, *a, **k):
            return lambda f: f

    fn.UserDataFunctions, fn.UserThrownError = UserDataFunctions, _Error
    fn.FabricSqlConnection = fn.UserDataFunctionContext = object
    pkg = types.ModuleType("fabric")
    pkg.functions = fn
    return pkg, fn


@pytest.fixture()
def app(monkeypatch):
    pkg, fn = _fake_fabric()
    monkeypatch.setitem(sys.modules, "fabric", pkg)
    monkeypatch.setitem(sys.modules, "fabric.functions", fn)
    spec = importlib.util.spec_from_file_location("function_app_under_test", UDF / "function_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Conn:
    def __init__(self, error=None):
        self.calls, self.error, self.committed, self.rolled_back, self.closed = [], error, False, False, False

    def connect(self):
        return self

    def cursor(self):
        return self

    def execute(self, sql, *args):
        self.calls.append((sql, args))
        if self.error:
            raise self.error

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def ctx(upn="alice@example.com"):
    return types.SimpleNamespace(executing_user={"PreferredUsername": upn, "Oid": "x", "TenantId": "t"})


def test_delivery_flag_executes_proc_with_signed_in_user(app):
    c = Conn()
    r = app.delivery_flag(c, ctx(), "o1", "INVESTIGATE", "late")
    assert r == {"saved": True, "message": "Saved."}
    sql, args = c.calls[0]
    assert sql == "EXEC wb.usp_set_delivery_flag @order_id = ?, @flag_type = ?, @comment = ?, @changed_by = ?"
    assert args == ("o1", "INVESTIGATE", "late", "alice@example.com") and c.committed and c.closed


def test_forecast_override_and_reorder_policy_parameters(app):
    c = Conn()
    app.forecast_override(c, ctx(), "toys", "HAM", "2026-12-14", 5, "promo")
    app.reorder_policy(c, ctx(), "HAM", "m1", 20, 10, 50, "")
    assert c.calls[0][0] == ("EXEC wb.usp_set_forecast_override @category_code = ?, @warehouse_code = ?, "
                             "@week_start = ?, @override_qty = ?, @reason = ?, @changed_by = ?")
    assert c.calls[0][1][-1] == "alice@example.com"
    assert c.calls[1][0].startswith("EXEC wb.usp_set_reorder_policy @warehouse_code = ?, @material_id = ?")
    assert c.calls[1][1] == ("HAM", "m1", 20, 10, 50, None, "alice@example.com")  # empty note -> NULL


def test_check_violation_is_a_message_not_a_stack_trace(app):
    err = RuntimeError("42000", "[42000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The UPDATE statement conflicted "
                       'with the CHECK constraint "ck_rp_levels". The conflict occurred in database "x". (547)')
    c = Conn(err)
    r = app.reorder_policy(c, ctx(), "HAM", "m1", 5, 10, 50, "n")
    assert r["saved"] is False and "Traceback" not in r["message"] and "ODBC" not in r["message"]
    assert r["message"] == "Levels must satisfy 0 <= safety stock <= reorder point <= max stock."
    assert c.rolled_back and c.closed


def test_no_user_no_write(app):
    c = Conn()
    with pytest.raises(_Error):
        app.delivery_flag(c, types.SimpleNamespace(executing_user={}), "o1", "RESOLVED", "")
    assert c.calls == []


def test_changed_by_is_never_a_parameter(app):
    tree = ast.parse((UDF / "function_app.py").read_text(encoding="utf-8"))
    for f in [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in TABLES]:
        assert "changed_by" not in [a.arg for a in f.args.args], f.name


def test_udf_source_has_no_inline_dml_and_no_secrets():
    src = (UDF / "function_app.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|SELECT|MERGE)\b", src, re.IGNORECASE)
    assert not re.search(r"password|secret|api[_-]?key|token", src, re.IGNORECASE)


def test_function_signatures_match_the_app_adapter():
    """Parameter names/order as in writeback.ts (bi/161-fabric-app)."""
    adapter = {"delivery_flag": ["order_id", "flag_type", "comment"],
               "forecast_override": ["category_code", "warehouse_code", "week_start", "override_qty", "reason"],
               "reorder_policy": ["warehouse_code", "material_id", "reorder_point", "safety_stock", "max_stock", "note"]}
    # Fabric rejects underscores in UDF parameter names: camelCase of the adapter's names.
    camel = lambda s: re.sub(r"_(\w)", lambda m: m.group(1).upper(), s)  # noqa: E731
    expected = {f: [camel(p) for p in ps] for f, ps in adapter.items()}
    tree = ast.parse((UDF / "function_app.py").read_text(encoding="utf-8"))
    got = {f.name: [a.arg for a in f.args.args][2:] for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in expected}
    assert got == expected
    meta = json.loads((UDF / "resources" / "functions.json").read_text(encoding="utf-8"))["functionsMetadata"]
    assert {m["name"]: [p["name"] for p in m["fabricProperties"]["fabricFunctionParameters"]] for m in meta} == expected
    definition = json.loads((UDF / "definition.json").read_text(encoding="utf-8"))
    assert {f["name"] for f in definition["functions"]} == set(expected)


def test_procedures_called_exist_in_ddl():
    ddl = (ROOT / "sql" / "03_writeback_procs.sql").read_text(encoding="utf-8")
    for t in TABLES:
        assert f"wb.usp_set_{t}" in (UDF / "function_app.py").read_text(encoding="utf-8")
        assert f"CREATE OR ALTER PROCEDURE wb.usp_set_{t}" in ddl


# ---- Gold load of the current wb rows
def _lib_dict(name):
    for node in ast.parse(LIB.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name:
            return ast.literal_eval(node.value)
    raise AssertionError(name)


@pytest.mark.parametrize("t", TABLES)
def test_gold_wb_columns_match_contract_without_changed_by(t):
    contract = yaml.safe_load((ROOT / f"contracts/gold/wb_{t}.yml").read_text(encoding="utf-8"))
    cols = [c["name"] for c in contract["columns"] if c["name"] not in ("changed_at", "_updated_at", "_run_id")]
    assert _lib_dict("WB_COLUMNS")[f"wb_{t}"] == cols
    assert "changed_by" not in cols
    assert contract["source"] == f"bronze.wb_{t}" and contract["load"] == "overwrite"


def test_gold_load_keys_match_contracts():
    src = LOAD.read_text(encoding="utf-8")
    loads = dict(re.findall(r'load\("(wb_\w+)", (\[[^\]]*\])\)', src))
    assert set(loads) == {f"wb_{t}" for t in TABLES}
    for table, key in loads.items():
        contract = yaml.safe_load((ROOT / f"contracts/gold/{table}.yml").read_text(encoding="utf-8"))
        assert ast.literal_eval(key) == contract["primary_key"], table
    assert "changed_by" not in "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    ast.parse("\n".join("" if line.startswith("%run ") else line for line in src.splitlines()))
    assert src.split("# CELL ********************")[1].strip().startswith("%run nb_silver_lib")
