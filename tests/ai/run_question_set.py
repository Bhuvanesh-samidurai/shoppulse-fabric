r"""Compute expected answers for docs/ai/question_set.yml as sp-agent-ai (#107).

Runs one Livy Spark session in shoppulse-feat-ai (lh_ai), reads Dev Gold by OneLake path (read only),
writes docs/ai/question_set_expected.json. Stops the session at the end.

    .venv\Scripts\python.exe tests\ai\run_question_set.py --secrets-file infra\secrets\sp-agent-ai.env
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import requests
import yaml
from azure.identity import ClientSecretCredential

API = "https://api.fabric.microsoft.com/v1"
ROOT = Path(__file__).parents[2]
GOLD = "abfss://shoppulse-data-dev@onelake.dfs.fabric.microsoft.com/lh_gold.Lakehouse/Tables/dbo"


def load_secrets(path):
    return dict(line.strip().split("=", 1) for line in Path(path).read_text().splitlines() if "=" in line and not line.startswith("#"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secrets-file", required=True)
    ap.add_argument("--workspace", default="shoppulse-feat-ai")
    args = ap.parse_args()
    s = load_secrets(args.secrets_file)
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == args.workspace)
    lh = next(i["id"] for i in requests.get(f"{API}/workspaces/{ws}/lakehouses", headers=h, timeout=60).json()["value"] if i["displayName"] == "lh_ai")
    base = f"{API}/workspaces/{ws}/lakehouses/{lh}/livyapi/versions/2023-12-01/sessions"

    qs = yaml.safe_load((ROOT / "docs/ai/question_set.yml").read_text(encoding="utf-8"))
    tables = sorted({t for q in qs for t in re.findall(r"dbo\.(\w+)", q["sql"])})
    code = ["import json"]
    code += [f'spark.read.format("delta").load("{GOLD}/{t}").createOrReplaceTempView("{t}")' for t in tables]
    code.append("out = {}")
    for q in qs:
        sql = q["sql"].replace("dbo.", "")
        code.append(f'out[{q["id"]!r}] = [r.asDict() for r in spark.sql({sql!r}).limit(5).collect()]')
    code.append("print(json.dumps(out, default=str))")

    sid = requests.post(base, headers=h, json={"name": "ai-question-set"}, timeout=60).json()["id"]
    try:
        t0 = time.time()
        while requests.get(f"{base}/{sid}", headers=h, timeout=60).json().get("state") != "idle":
            if time.time() - t0 > 1200:
                raise TimeoutError("Spark session did not start in 20 min (F2 busy?)")
            time.sleep(10)
        st = requests.post(f"{base}/{sid}/statements", headers=h, json={"code": "\n".join(code), "kind": "pyspark"}, timeout=60).json()
        while True:
            time.sleep(5)
            r = requests.get(f"{base}/{sid}/statements/{st['id']}", headers=h, timeout=60).json()
            if r.get("state") in ("available", "error", "cancelled"):
                break
        text = r["output"]["data"]["text/plain"] if r["output"].get("status") == "ok" else json.dumps(r["output"])
        line = next((ln for ln in text.splitlines() if ln.startswith("{")), None)
        if not line:
            print(text[-3000:])
            return 1
        res = json.loads(line)
        (ROOT / "docs/ai/question_set_expected.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        for k, v in res.items():
            print(k, v[:3])
        return 0
    finally:
        requests.delete(f"{base}/{sid}", headers=h, timeout=60)


if __name__ == "__main__":
    raise SystemExit(main())
