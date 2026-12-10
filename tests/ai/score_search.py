r"""Score lh_ai.ai_search_eval against tests/ai/search_labels.yml as sp-agent-ai (#106).

Reads only (query_id, kind, rank, review_id, score) from the eval table (no review text), writes
docs/ai/search_eval.json and prints hit@1, hit@5, MRR per text kind, the random baseline and the top scores
of the no-match queries.

    .venv\Scripts\python.exe tests\ai\score_search.py --secrets-file infra\secrets\sp-agent-ai.env
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import requests
import yaml
from azure.identity import ClientSecretCredential

API = "https://api.fabric.microsoft.com/v1"
ROOT = Path(__file__).parents[2]


def load_secrets(path):
    return dict(ln.strip().split("=", 1) for ln in Path(path).read_text().splitlines() if "=" in ln and not ln.startswith("#"))


def fetch_rows(secrets_file, workspace):
    s = load_secrets(secrets_file)
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == workspace)
    lh = next(i["id"] for i in requests.get(f"{API}/workspaces/{ws}/lakehouses", headers=h, timeout=60).json()["value"] if i["displayName"] == "lh_ai")
    base = f"{API}/workspaces/{ws}/lakehouses/{lh}/livyapi/versions/2023-12-01/sessions"
    sid = requests.post(base, headers=h, json={"name": "ai-search-score"}, timeout=60).json()["id"]
    try:
        t0 = time.time()
        while requests.get(f"{base}/{sid}", headers=h, timeout=60).json().get("state") != "idle":
            if time.time() - t0 > 1200:
                raise TimeoutError("Spark session did not start in 20 min (F2 busy?)")
            time.sleep(10)
        code = (
            "import json\n"
            f'p="abfss://{workspace}@onelake.dfs.fabric.microsoft.com/lh_ai.Lakehouse/Tables/dbo/ai_search_eval"\n'
            'rows=[[r.query_id,r.kind,r.rank,r.review_id[:8],float(r.score),r.embedding_model] for r in spark.read.format("delta").load(p).collect()]\n'
            "print(json.dumps(rows))"
        )
        st = requests.post(f"{base}/{sid}/statements", headers=h, json={"code": code, "kind": "pyspark"}, timeout=60).json()
        while True:
            time.sleep(5)
            r = requests.get(f"{base}/{sid}/statements/{st['id']}", headers=h, timeout=60).json()
            if r.get("state") in ("available", "error", "cancelled"):
                break
        text = r["output"]["data"]["text/plain"]
        return json.loads(next(ln for ln in text.splitlines() if ln.startswith("[")))
    finally:
        requests.delete(f"{base}/{sid}", headers=h, timeout=60)


def score(rows, labels, n_docs=37):
    out = {}
    for kind in sorted({r[1] for r in rows}):
        per = {}
        for q, spec in labels.items():
            hits = sorted((r for r in rows if r[0] == q and r[1] == kind), key=lambda r: r[2])
            rel = {str(x) for x in spec["relevant"]}
            ranked = [r[3] for r in hits]
            per[q] = {"top1": hits[0][4] if hits else None, "relevant": len(rel),
                      "first_hit_rank": next((i + 1 for i, rid in enumerate(ranked) if rid in rel), None)}
        ans = {q: v for q, v in per.items() if v["relevant"]}
        k = 5
        out[kind] = {
            "queries_answerable": len(ans),
            "hit@1": sum(v["first_hit_rank"] == 1 for v in ans.values()) / len(ans),
            "hit@5": sum(v["first_hit_rank"] is not None and v["first_hit_rank"] <= k for v in ans.values()) / len(ans),
            "mrr": sum(1 / v["first_hit_rank"] for v in ans.values() if v["first_hit_rank"]) / len(ans),
            "random_hit@5_baseline": round(sum(1 - _miss(n_docs, v["relevant"], k) for v in ans.values()) / len(ans), 3),
            "top1_score_answerable_mean": round(sum(v["top1"] for v in ans.values()) / len(ans), 4),
            "top1_score_no_match": {q: round(v["top1"], 4) for q, v in per.items() if not v["relevant"]},
            "per_query": per,
        }
    return out


def _miss(n, rel, k):
    """Probability that a random top-k contains none of `rel` relevant documents out of n."""
    p = 1.0
    for i in range(k):
        p *= (n - rel - i) / (n - i)
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secrets-file", required=True)
    ap.add_argument("--workspace", default="shoppulse-feat-ai")
    args = ap.parse_args()
    labels = yaml.safe_load((ROOT / "tests/ai/search_labels.yml").read_text(encoding="utf-8"))
    rows = fetch_rows(args.secrets_file, args.workspace)
    res = score(rows, labels)
    res["embedding_models"] = sorted({r[5] for r in rows})
    (ROOT / "docs/ai/search_eval.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    for kind, v in res.items():
        if isinstance(v, dict):
            print(kind, {k: v[k] for k in ("hit@1", "hit@5", "mrr", "random_hit@5_baseline", "top1_score_answerable_mean", "top1_score_no_match")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
