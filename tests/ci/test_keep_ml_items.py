"""#153: the orphan clean-up keeps the six hand-created ML items, and only those."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "ci"))
import deploy
from deploy import KEEP_ITEMS, KEEP_REGEX

ML = ROOT / "fabric" / "data"


def kept(name: str) -> bool:
    """Same test fabric-cicd 1.4.0 applies (_base_publisher: regex_pattern.match(name))."""
    return bool(re.compile(KEEP_REGEX).match(name))


def test_six_ml_items_are_kept():
    assert len(KEEP_ITEMS) == 6
    assert all(kept(n) for n in KEEP_ITEMS)


def test_nothing_else_is_kept():
    for name in ("demand_forecast_old", "x_demand_forecast", "shoppulse-reorder2", "nb_ml_reorder_run",
                 "lh_ml", "delivery_delay", "shoppulse-delivery-delay-copy", ""):
        assert not kept(name), name


def test_names_match_the_notebooks():
    """A renamed experiment or model in the code must be renamed here too, or CI deletes the hand-made item."""
    code = "\n".join(p.read_text(encoding="utf-8") for p in ML.glob("nb_ml_*.Notebook/notebook-content.py"))
    for name in KEEP_ITEMS:
        assert f'"{name}"' in code, f"{name} not referenced by any nb_ml_* notebook"


def test_unpublish_call_passes_the_regex():
    src = pathlib.Path(deploy.__file__).read_text(encoding="utf-8")
    calls = re.findall(r"unpublish_all_orphan_items\(([^)]*)\)", src)
    assert calls and all("item_name_exclude_regex=KEEP_REGEX" in c for c in calls), calls
