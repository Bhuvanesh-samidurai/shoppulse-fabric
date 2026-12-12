"""Deploy fabric/data, fabric/bi and fabric/ai to a ShopPulse environment with fabric-cicd.

Used by CI (dev / test / prod, credentials from AZURE_* env vars) and by agents
for their own feature workspace (credentials from their secrets file):

    python infra/ci/deploy.py --env dev
    python infra/ci/deploy.py --env feat --agent de1 --secrets-file infra/secrets/sp-agent-de1.env

Rules (SPEC §4):
- feat: data and bi go to shoppulse-feat-<agent>; for --agent ai only fabric/ai goes to
  shoppulse-feat-ai. Nothing is unpublished.
- ai (#104): no Dev/Test target; prod deploys fabric/ai to shoppulse-ai-prod and never unpublishes there.
- --dry-run prints the plan (workspace, items, parameter.yml swaps) without credentials.
- dev/test/prod: data -> shoppulse-data-<env>, bi -> shoppulse-bi-<env>; items no longer
  in the repo are unpublished, except data items (lakehouse, SQL DB, eventhouse,
  KQL DB, warehouse), which fabric-cicd never deletes unless a feature flag is set.
- After publishing, every semantic model in the workspace is refreshed once: a Direct Lake model
  shows no data until it is framed (found in #69: Dev report empty after the CI deploy).
  CI passes --no-refresh and runs --refresh-only after the DDL notebooks, because a model can read
  tables and shortcuts that DDL creates (#150: Test refresh failed on lh_ml pred_delivery_delay).
  Feature deploys keep refresh-on-publish.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
PARTS = ("data", "bi", "ai")
AGENTS = ("mgr", "de1", "de2", "bi", "ds", "ai")

# ML items created by hand (a service principal cannot create them, docs/cicd.md). They are not in the repo, so the
# orphan clean-up would delete them (#153). fabric-cicd applies the regex with re.match, so anchor both ends.
KEEP_ITEMS = (
    "shoppulse-delivery-delay", "shoppulse-demand-forecast-v2", "shoppulse-reorder",   # MLExperiment
    "shoppulse-demand-forecast",   # old demand experiment name, stuck in Fabric; drop once #155 is on dev
                                   # (tests/ci/test_keep_ml_items.py then flags it as unused)
    "delivery_delay_purchase", "delivery_delay_shipped", "demand_forecast",          # MLModel
)
KEEP_REGEX = "^(" + "|".join(re.escape(n) for n in KEEP_ITEMS) + ")$"


def parts_for(env: str, agent: str | None) -> tuple[str, ...]:
    """Which parts an environment receives (SPEC Phase 10, #104).

    fabric/ai has no Dev or Test target: it goes to shoppulse-feat-ai (agent ai only) and to
    shoppulse-ai-prod in the prod job. The AI agent's feature workspace gets fabric/ai only.
    """
    if env == "feat":
        return ("ai",) if agent == "ai" else ("data", "bi")
    if env == "prod":
        return PARTS
    return ("data", "bi")


def workspace_for(env: str, part: str, agent: str | None) -> str:
    if env == "feat":
        return f"shoppulse-feat-{agent}"
    return f"shoppulse-{part}-{env}"


def unpublishes(env: str, part: str) -> bool:
    """Orphan clean-up: Dev/Test/Prod for data and bi. Never in feature workspaces, never for ai
    (shoppulse-ai-prod also holds items built by hand, such as lh_ai and the Activator)."""
    return env != "feat" and part != "ai"


def dry_run_plan(env: str, part: str, agent: str | None, folder: pathlib.Path) -> list[str]:
    """Offline plan: target workspace, items, and the parameter.yml swaps that apply to this env.

    No credentials and no API calls; `$workspace...` tokens are shown as fabric-cicd will resolve them.
    """
    import yaml

    lines = [f"[{part}] fabric/{part} -> {workspace_for(env, part, agent)} (environment '{env}')"]
    items = sorted(p.parent.name for p in folder.rglob(".platform"))
    lines += [f"  item  {name}" for name in items]
    params = folder / "parameter.yml"
    rules = (yaml.safe_load(params.read_text()) or {}).get("find_replace", []) if params.exists() else []
    for r in rules:
        target = (r.get("replace_value") or {}).get(env)
        if target is None:
            continue
        suffix = "." + r["item_type"] if r.get("item_type") else ""
        hits = [
            f.relative_to(folder).as_posix()
            for f in folder.rglob("*")
            if f.is_file() and f.parent.name != "__pycache__"
            and (not suffix or any(p.endswith(suffix) for p in f.relative_to(folder).parts))
            and r["find_value"] in f.read_text(encoding="utf-8", errors="ignore")
        ]
        lines.append(f"  swap  {r['find_value']!r} -> {target!r} in {len(hits)} file(s)")
        lines += [f"          {h}" for h in hits]
    lines.append(f"  unpublish orphans: {'yes' if unpublishes(env, part) else 'no'}")
    return lines


def load_secrets(path: str | None) -> dict[str, str]:
    values = dict(os.environ)
    if path:
        for line in pathlib.Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    missing = [k for k in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET") if not values.get(k)]
    if missing:
        sys.exit(f"Missing credentials: {', '.join(missing)} (set env vars or pass --secrets-file)")
    return values


def has_items(folder: pathlib.Path) -> bool:
    return folder.is_dir() and any(folder.rglob(".platform"))


# Local build/editor leftovers that must never become item definition parts. fabric-cicd uploads
# every file in an item folder; a __pycache__/*.pyc inside a notebook folder made the Fabric API
# reject the notebook ("definition parts with empty payload", found in #13).
ARTEFACTS = ("__pycache__", "*.pyc", "*.pyo", ".ipynb_checkpoints", ".DS_Store", "Thumbs.db")


def stage(folder: pathlib.Path, target: pathlib.Path) -> pathlib.Path:
    """Copy folder to target without ARTEFACTS and return the copy (deploys read from the copy)."""
    shutil.copytree(folder, target, ignore=shutil.ignore_patterns(*ARTEFACTS))
    return target


def refresh_semantic_models(workspace_id: str, cred) -> None:
    """Full refresh (Direct Lake framing) of every semantic model in the workspace; raises if one fails."""
    import requests

    api = f"https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}/datasets"
    h = {"Authorization": "Bearer " + cred.get_token("https://analysis.windows.net/powerbi/api/.default").token}
    for ds in requests.get(api, headers=h, timeout=60).json().get("value", []):
        r = requests.post(f"{api}/{ds['id']}/refreshes", headers=h, json={"type": "full"}, timeout=60)
        if not r.ok:
            raise RuntimeError(f"refresh of {ds['name']} not started: {r.status_code} {r.text[:300]}")
        for _ in range(60):
            time.sleep(5)
            last = requests.get(f"{api}/{ds['id']}/refreshes?$top=1", headers=h, timeout=60).json()["value"][0]
            if last["status"] != "Unknown":
                break
        if last["status"] != "Completed":
            raise RuntimeError(f"refresh of {ds['name']} {last['status']}: {last.get('serviceExceptionJson', '')}")
        print(f"refreshed semantic model {ds['name']}")


def refresh_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Parts whose repo folder holds a semantic model (only those workspaces need a Direct Lake refresh)."""
    return tuple(p for p in parts if any((ROOT / "fabric" / p).glob("*.SemanticModel")))


def workspace_id_by_name(name: str, cred) -> str:
    import requests

    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    for w in requests.get("https://api.fabric.microsoft.com/v1/workspaces", headers=h, timeout=60).json().get("value", []):
        if w["displayName"] == name:
            return w["id"]
    raise RuntimeError(f"workspace {name} not found or not visible to this identity")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=["feat", "dev", "test", "prod"])
    ap.add_argument("--agent", choices=AGENTS, help="required for --env feat")
    ap.add_argument("--part", choices=[*PARTS, "all"], default="all")
    ap.add_argument("--secrets-file", help="KEY=VALUE file with AZURE_* credentials")
    ap.add_argument("--dry-run", action="store_true", help="print the plan offline; no credentials, no API calls")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--no-refresh", action="store_true",
                      help="publish only; CI refreshes later, after the DDL notebooks (#150)")
    mode.add_argument("--refresh-only", action="store_true",
                      help="no publish; refresh the semantic models of this environment's workspaces (#150)")
    args = ap.parse_args()
    if args.env == "feat" and not args.agent:
        ap.error("--agent is required with --env feat")

    parts = parts_for(args.env, args.agent)
    if args.part != "all":
        parts = tuple(p for p in parts if p == args.part)
    if args.dry_run:
        for part in parts:
            folder = ROOT / "fabric" / part
            print("\n".join(dry_run_plan(args.env, part, args.agent, folder)) if has_items(folder)
                  else f"[{part}] no items in fabric/{part}, skipped")
        return 0

    from azure.identity import ClientSecretCredential
    from fabric_cicd import (
        FabricWorkspace,
        change_log_level,
        publish_all_items,
        unpublish_all_orphan_items,
    )

    if os.environ.get("RUNNER_DEBUG") == "1":
        change_log_level("DEBUG")

    s = load_secrets(args.secrets_file)
    cred = ClientSecretCredential(s["AZURE_TENANT_ID"], s["AZURE_CLIENT_ID"], s["AZURE_CLIENT_SECRET"])

    if args.refresh_only:
        for part in refresh_parts(parts):
            ws_name = workspace_for(args.env, part, args.agent)
            print(f"[{part}] refreshing semantic models in {ws_name}")
            refresh_semantic_models(workspace_id_by_name(ws_name, cred), cred)
        return 0

    for part in parts:
        folder = ROOT / "fabric" / part
        ws_name = workspace_for(args.env, part, args.agent)
        if not has_items(folder):
            print(f"[{part}] no items in fabric/{part}, skipped")
            continue
        print(f"[{part}] deploying fabric/{part} -> {ws_name} (environment '{args.env}')")
        try:
            with tempfile.TemporaryDirectory(prefix="shoppulse-deploy-") as tmp:
                staged = stage(folder, pathlib.Path(tmp) / part)
                ws = FabricWorkspace(
                    workspace_name=ws_name,
                    repository_directory=str(staged),
                    environment=args.env,
                    token_credential=cred,
                )
                publish_all_items(ws)
                if unpublishes(args.env, part):
                    unpublish_all_orphan_items(ws, item_name_exclude_regex=KEEP_REGEX)
                if part in refresh_parts((part,)) and not args.no_refresh:
                    refresh_semantic_models(ws.workspace_id, cred)
        except Exception as exc:
            print(
                f"\nDeploy to {ws_name} failed: {exc}\n"
                "Common causes: capacity fabcapacity1 is paused (resume it in the Azure portal), "
                "or this identity lacks a role on the workspace (see SPEC §4a).",
                file=sys.stderr,
            )
            raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
