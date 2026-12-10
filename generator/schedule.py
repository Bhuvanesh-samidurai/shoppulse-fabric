"""Switch the 15-minute micro-batch schedule on or off (owner: DE1, issue #41).

    python -m generator.schedule status --workspace shoppulse-feat-de1 --secrets-file infra/secrets/sp-agent-de1.env
    python -m generator.schedule on     --workspace shoppulse-feat-de1 --secrets-file infra/secrets/sp-agent-de1.env --hours 2
    python -m generator.schedule off    --workspace shoppulse-feat-de1 --secrets-file infra/secrets/sp-agent-de1.env
    python -m generator.schedule run    --workspace shoppulse-data-prod --notebook nb_ingest_ref   # one run now, as Bhuvanesh
    python -m generator.schedule on     --workspace shoppulse-data-dev --item scoring --at 03:00 --days 1   # pl_ml_scoring daily (#96)

Schedules nb_silver_microbatch every `microbatch_minutes` (default 15) through the Fabric job scheduler API.
Fabric keeps schedules outside Git, so every deploy leaves the schedule as it is: off unless someone turns it on.
F2 rule (SPEC §4): only while live data runs. Every schedule gets an end time (--hours, default 2), so a
forgotten schedule stops by itself. The scheduled runs use the identity that created the schedule: in a feature
workspace the agent (--secrets-file); in Dev, Test and Prod a person or CI identity with rights on the workspace
(without --secrets-file it signs in as Bhuvanesh, like generator.capacity).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys

import requests

API = "https://api.fabric.microsoft.com/v1"
NOTEBOOK = "nb_silver_microbatch"
ROOT = pathlib.Path(__file__).resolve().parents[1]
# --item: what the schedule starts. name, Fabric item type, job type (#96 adds the daily scoring pipeline).
ITEMS = {"microbatch": (NOTEBOOK, "Notebook", "RunNotebook"), "scoring": ("pl_ml_scoring", "DataPipeline", "Pipeline")}


def daily_body(enabled: bool, at: str, days: float, now: dt.datetime | None = None) -> dict:
    """Daily run at `at` (HH:MM, UTC) for `days` days, then it stops by itself (F2 rule)."""
    now = (now or dt.datetime.now(dt.UTC)).replace(microsecond=0, tzinfo=None)
    return {"enabled": enabled, "configuration": {
        "type": "Daily", "times": [at], "localTimeZoneId": "UTC",
        "startDateTime": now.isoformat() + "Z", "endDateTime": (now + dt.timedelta(days=days)).isoformat() + "Z"}}


def schedule_body(enabled: bool, minutes: int, hours: float, now: dt.datetime | None = None) -> dict:
    now = (now or dt.datetime.now(dt.UTC)).replace(microsecond=0, tzinfo=None)
    return {"enabled": enabled, "configuration": {
        "type": "Cron", "interval": int(minutes), "localTimeZoneId": "UTC",
        "startDateTime": now.isoformat() + "Z", "endDateTime": (now + dt.timedelta(hours=hours)).isoformat() + "Z"}}


def _headers(secrets_file: str | None) -> dict:
    if secrets_file:
        sys.path.insert(0, str(ROOT / "infra" / "ci"))
        from azure.identity import ClientSecretCredential
        from deploy import load_secrets

        s = load_secrets(secrets_file)
        cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])
    else:
        from azure.identity import (
            InteractiveBrowserCredential,
            TokenCachePersistenceOptions,
        )

        cred = InteractiveBrowserCredential(tenant_id="c830d8b6-3b34-4cf4-8b77-ada50aea1e53",
                                            login_hint="bhuvi_fabric@buvanesh80outlook.onmicrosoft.com",
                                            cache_persistence_options=TokenCachePersistenceOptions(name="shoppulse-bootstrap"))
    return {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}


def run_once(h: dict, ws: str, nb: str, name: str, workspace: str, secrets_file: str | None, timeout_min: int = 60) -> int:
    """Start one notebook run now and wait for it (as the identity that started it)."""
    import time

    r = requests.post(f"{API}/workspaces/{ws}/items/{nb}/jobs/instances?jobType=RunNotebook", headers=h, timeout=60)
    if r.status_code != 202:
        sys.exit(f"could not start {name}: {r.status_code} {r.text[:300]}")
    print(f"running {name} in {workspace} ...", flush=True)
    loc, t0, job = r.headers["Location"], time.time(), {}
    while time.time() - t0 < timeout_min * 60:
        time.sleep(15)
        job = requests.get(loc, headers=_headers(secrets_file), timeout=60).json()
        if job.get("status") in ("Completed", "Failed", "Cancelled", "Deduped"):
            break
    print(f"  {job.get('status')} {job.get('failureReason') or ''}")
    return 0 if job.get("status") == "Completed" else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["on", "off", "status", "run"], help="run = start --notebook once now and wait")
    ap.add_argument("--notebook", default=NOTEBOOK, help="for run: any notebook in the workspace (default: the micro-batch)")
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--secrets-file")
    ap.add_argument("--minutes", type=int, default=15, help="interval (vl_shoppulse microbatch_minutes)")
    ap.add_argument("--hours", type=float, default=2, help="schedule ends after this many hours")
    ap.add_argument("--item", choices=list(ITEMS), default="microbatch", help="microbatch (every --minutes) or scoring (daily at --at)")
    ap.add_argument("--at", default="03:00", help="scoring: daily time HH:MM UTC")
    ap.add_argument("--days", type=float, default=1, help="scoring: the schedule ends after this many days")
    a = ap.parse_args()
    target, item_type, job_type = ITEMS[a.item]
    h = _headers(a.secrets_file)
    ws = next((w["id"] for w in requests.get(f"{API}/workspaces", headers=h, timeout=60).json()["value"]
               if w["displayName"] == a.workspace), None)
    if not ws:
        sys.exit(f"workspace {a.workspace} not visible to this identity")
    name = a.notebook if a.action == "run" else target
    nb = next((i["id"] for i in requests.get(f"{API}/workspaces/{ws}/items?type={'Notebook' if a.action == 'run' else item_type}",
                                             headers=h, timeout=60).json()["value"] if i["displayName"] == name), None)
    if not nb:
        sys.exit(f"{name} is not deployed in {a.workspace}")
    if a.action == "run":
        return run_once(h, ws, nb, name, a.workspace, a.secrets_file)
    base = f"{API}/workspaces/{ws}/items/{nb}/jobs/{job_type}/schedules"
    schedules = requests.get(base, headers=h, timeout=60).json().get("value", [])
    if a.action == "status":
        print(json.dumps([{k: s.get(k) for k in ("id", "enabled", "configuration")} for s in schedules], indent=1) if schedules else "no schedule")
        return 0
    if a.action == "off":
        for s in schedules:
            if s.get("enabled"):
                r = requests.patch(f"{base}/{s['id']}", headers=h, json={"enabled": False, "configuration": s["configuration"]}, timeout=60)
                r.raise_for_status()
        print(f"{target} schedule off in {a.workspace} ({len(schedules)} schedule(s))")
        return 0
    body = daily_body(True, a.at, a.days) if a.item == "scoring" else schedule_body(True, a.minutes, a.hours)
    r = (requests.patch(f"{base}/{schedules[0]['id']}", headers=h, json=body, timeout=60) if schedules
         else requests.post(base, headers=h, json=body, timeout=60))
    if r.status_code not in (200, 201):
        sys.exit(f"could not switch the schedule on: {r.status_code} {r.text[:300]}")
    when = f"daily at {a.at} UTC" if a.item == "scoring" else f"every {a.minutes} min"
    print(f"{target} {when} in {a.workspace} until {body['configuration']['endDateTime']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
