"""#153/#156: the orphan clean-up keeps the hand-created ML items, and only those."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "ci"))
import deploy
from deploy import KEEP_ITEMS, KEEP_REGEX

ML = ROOT / "fabric" / "data"
# Names kept for a transition only (old name of a renamed item). Each entry needs a reason and is removed later.
TRANSITION = {
    "shoppulse-demand-forecast": "old name, renamed to -v2 (#155, #156)",
    "shoppulse-demand-forecast-v2": "kept before #155 puts it in nb_ml_demand_train, so it can be created by hand first",
}
NAME_PATTERNS = [
    r'EXPERIMENT\s*=\s*"([^"]+)"',            # experiment constant
    r'set_experiment\("([^"]+)"\)',           # inline experiment name
    r'registered_model_name="([^"]+)"',       # inline model name
    r'"\w+":\s*\("([a-z0-9_]+)",',            # STAGES = {"stage": ("model_name", ...)} in nb_ml_delivery_train
]


def kept(name: str) -> bool:
    """Same test fabric-cicd 1.4.0 applies (_base_publisher: regex_pattern.match(name))."""
    return bool(re.compile(KEEP_REGEX).match(name))


def code_names() -> set[str]:
    code = "\n".join(p.read_text(encoding="utf-8") for p in ML.glob("nb_ml_*.Notebook/notebook-content.py"))
    return {m for pat in NAME_PATTERNS for m in re.findall(pat, code)}


def test_all_kept_names_match():
    assert all(kept(n) for n in KEEP_ITEMS)


def test_nothing_else_is_kept():
    for name in ("demand_forecast_old", "x_demand_forecast", "shoppulse-reorder2", "nb_ml_reorder_run",
                 "lh_ml", "delivery_delay", "shoppulse-delivery-delay-copy", "shoppulse-demand-forecast-v3", ""):
        assert not kept(name), name


def test_every_ml_name_in_the_notebooks_is_kept():
    """The direction that protects data: a name used by code but missing here gets deleted by the next deploy."""
    names = code_names()
    assert len(names) >= 6, f"name extraction broke: {sorted(names)}"
    missing = sorted(n for n in names if not kept(n))
    assert not missing, f"add to KEEP_ITEMS in infra/ci/deploy.py: {missing}"


def test_kept_names_are_used_or_in_transition():
    unused = sorted(set(KEEP_ITEMS) - code_names() - set(TRANSITION))
    assert not unused, f"KEEP_ITEMS names no nb_ml_* notebook uses: {unused}"


def test_unpublish_call_passes_the_regex():
    src = pathlib.Path(deploy.__file__).read_text(encoding="utf-8")
    calls = re.findall(r"unpublish_all_orphan_items\(([^)]*)\)", src)
    assert calls and all("item_name_exclude_regex=KEEP_REGEX" in c for c in calls), calls
