"""Static checks for the Ask ShopPulse question set (#107)."""
from pathlib import Path

import yaml

QS = yaml.safe_load((Path(__file__).parents[2] / "docs/ai/question_set.yml").read_text(encoding="utf-8"))


def test_twelve_unique_questions():
    assert len(QS) == 12
    assert len({q["id"] for q in QS}) == 12


def test_each_question_has_text_and_read_only_sql():
    for q in QS:
        assert q.get("en") or q.get("de"), q["id"]
        sql = q["sql"].strip().upper()
        assert sql.startswith("SELECT"), q["id"]
        for word in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "MERGE ", "ALTER ", "CREATE "):
            assert word not in sql, (q["id"], word)


def test_both_languages_covered():
    assert sum("de" in q for q in QS) >= 5
    assert sum("en" in q for q in QS) >= 5


def test_gold_tables_only():
    for q in QS:
        for token in q["sql"].replace("\n", " ").split():
            if token.startswith("dbo."):
                assert token.split(".")[1].startswith(("fact_", "dim_")), (q["id"], token)
