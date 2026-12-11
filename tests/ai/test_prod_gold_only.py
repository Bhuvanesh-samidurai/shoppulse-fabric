"""#141: Prod AI reads Gold only. After the prod swaps, no notebook reads Bronze/Silver before a guard that raises."""
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
AI = ROOT / "fabric" / "ai"
PARAMS = yaml.safe_load((AI / "parameter.yml").read_text())["find_replace"]
NON_GOLD = re.compile(r"lh_bronze|lh_silver|shop_review|silver\.review", re.IGNORECASE)
GUARD = re.compile(r'RUN_ENV = "(\w+)"\nif RUN_ENV != "feat":\n    raise RuntimeError')


def prod_text(path: pathlib.Path, item_type: str) -> str:
    text = path.read_text(encoding="utf-8")
    for r in PARAMS:
        if r["item_type"] == item_type:
            text = text.replace(r["find_value"], r["replace_value"]["prod"])
    return text


def notebooks():
    return sorted(AI.glob("*.Notebook/notebook-content.py"))


def code_only(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def test_feat_keeps_dev_text_reads_and_guard_open():
    for nb in notebooks():
        text = nb.read_text(encoding="utf-8")
        if nb.parent.name.startswith("nb_ai_review_"):
            assert GUARD.search(text).group(1) == "feat", nb.parent.name


def test_prod_review_notebooks_raise_before_any_non_gold_read():
    review = [nb for nb in notebooks() if nb.parent.name.startswith("nb_ai_review_")]
    assert len(review) == 3
    for nb in review:
        text = code_only(prod_text(nb, "Notebook"))
        g = GUARD.search(text)
        assert g and g.group(1) == "prod", f"{nb.parent.name}: prod guard not flipped"
        first_read = NON_GOLD.search(text)
        assert first_read and g.start() < first_read.start(), f"{nb.parent.name}: guard must precede the first read"


def test_prod_other_notebooks_never_touch_bronze_or_silver():
    for nb in notebooks():
        if nb.parent.name.startswith("nb_ai_review_"):
            continue
        assert not NON_GOLD.search(code_only(prod_text(nb, "Notebook"))), nb.parent.name


def test_data_agent_source_is_gold_only():
    for f in (AI / "da_shoppulse.DataAgent").rglob("*.json"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"lh_bronze|lh_silver", text), f.name
