"""Static checks for the review search eval (#106): labels and notebook queries stay in sync."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]
LABELS = yaml.safe_load((ROOT / "tests/ai/search_labels.yml").read_text(encoding="utf-8"))
NB = (ROOT / "fabric/ai/nb_ai_review_embed.Notebook/notebook-content.py").read_text(encoding="utf-8")


def test_ten_queries_two_without_match():
    assert len(LABELS) == 10
    assert sum(not v["relevant"] for v in LABELS.values()) == 2


def test_ids_are_8_hex_chars():
    for q, v in LABELS.items():
        for rid in v["relevant"]:
            assert re.fullmatch(r"[0-9a-f]{8}", str(rid)), (q, rid)


def test_notebook_queries_match_label_ids_and_languages():
    found = re.findall(r'\("(q\d\d)", "(de|en)", "', NB)
    assert [(q, LABELS[q]["lang"]) for q, _ in found] == [(q, lang) for q, lang in found]
    assert {q for q, _ in found} == set(LABELS)


def test_embedding_model_pinned_and_recorded():
    assert 'EMB_MODEL = "text-embedding-ada-002"' in NB
    assert "set_embedding_deployment_name(EMB_MODEL)" in NB
    assert '"embedding_model"' in NB


def test_no_review_text_is_persisted_with_the_vectors():
    cut = NB.split("e.write.format")[0].split("if n:")[1]
    assert '"text"' not in cut.split("select(")[1], "embedding table must not carry the review text"


def test_scorer_math_on_a_tiny_example():
    import importlib.util

    spec = importlib.util.spec_from_file_location("score_search", ROOT / "tests/ai/score_search.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    labels = {"a": {"lang": "en", "relevant": ["r1"]}, "n": {"lang": "en", "relevant": []}}
    rows = [["a", "de", 1, "x0", 0.9, "m"], ["a", "de", 2, "r1", 0.8, "m"], ["n", "de", 1, "x0", 0.5, "m"]]
    res = mod.score(rows, labels)["de"]
    assert res["hit@1"] == 0 and res["hit@5"] == 1 and res["mrr"] == 0.5
    assert res["top1_score_no_match"] == {"n": 0.5}
    assert 0.1 < mod._miss(37, 1, 5) < 0.9  # random top-5 of 37 with one relevant doc misses ~86%
