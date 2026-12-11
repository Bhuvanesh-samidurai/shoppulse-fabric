"""fabric/ai deploy target (#104): feat-ai and ai-prod only, Prod Gold swap, no Dev ID left for Prod."""
import pathlib
import re
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "ci"))
from deploy import AGENTS, dry_run_plan, parts_for, unpublishes, workspace_for  # noqa: E402

AI = ROOT / "fabric" / "ai"
PARAMS = yaml.safe_load((AI / "parameter.yml").read_text())["find_replace"]
DEV_DATA_WS = "17e02724-7af2-4e0e-8cb3-1dde9b78afe5"
GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def test_ai_targets_only_feat_ai_and_prod():
    assert "ai" in AGENTS
    assert parts_for("feat", "ai") == ("ai",)
    assert workspace_for("feat", "ai", "ai") == "shoppulse-feat-ai"
    assert "ai" in parts_for("prod", None)
    assert workspace_for("prod", "ai", None) == "shoppulse-ai-prod"
    for env in ("dev", "test"):
        assert "ai" not in parts_for(env, None), f"fabric/ai must not deploy to {env}"
    for agent in ("mgr", "de1", "de2", "bi", "ds"):
        assert parts_for("feat", agent) == ("data", "bi")


def test_ai_prod_never_unpublishes():
    assert not unpublishes("prod", "ai")
    assert unpublishes("prod", "data") and unpublishes("prod", "bi")
    assert not unpublishes("feat", "data")


def test_every_rule_has_prod_and_no_dev_or_test_target():
    for r in PARAMS:
        assert set(r["replace_value"]) == {"prod"}, r["find_value"]
        assert "data-dev" not in r["replace_value"]["prod"]


def test_rules_match_the_repo():
    """Every find_value occurs in an item of its type, so a rename cannot silently skip the swap."""
    for r in PARAMS:
        files = [f for f in AI.glob(f"*.{r['item_type']}/**/*") if f.is_file()]
        assert any(r["find_value"] in f.read_text(encoding="utf-8", errors="ignore") for f in files), r["find_value"]


def test_no_unswapped_dev_reference_reaches_prod():
    """After the prod swaps, no item under fabric/ai points at shoppulse-data-dev, by name or by ID."""
    dev_ids = {r["find_value"] for r in PARAMS if GUID.fullmatch(r["find_value"])} | {DEV_DATA_WS}
    for f in AI.rglob("*"):
        if not f.is_file() or f.name == "parameter.yml" or "__pycache__" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        item_type = next((p.rsplit(".", 1)[1] for p in f.relative_to(AI).parts if "." in p), "")
        for r in PARAMS:
            if r["item_type"] == item_type:
                text = text.replace(r["find_value"], r["replace_value"]["prod"])
        rel = f.relative_to(AI).as_posix()
        assert "shoppulse-data-dev" not in text, rel
        assert not dev_ids & set(GUID.findall(text)), rel


@pytest.mark.parametrize("env,expect", [("prod", "shoppulse-data-prod"), ("feat", None)])
def test_dry_run_plan_shows_target_and_gold(env, expect):
    plan = "\n".join(dry_run_plan(env, "ai", "ai" if env == "feat" else None, AI))
    assert f"-> {workspace_for(env, 'ai', 'ai')}" in plan
    assert "unpublish orphans: no" in plan
    if expect:
        assert "$workspace.shoppulse-data-prod.$items.Lakehouse.lh_gold.$id" in plan
        assert 'SRC_WS = "shoppulse-data-prod"' in plan
    else:
        assert "swap" not in plan
