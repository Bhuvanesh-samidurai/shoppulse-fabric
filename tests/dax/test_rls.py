"""Row-level security of sm_shoppulse, tested through the XMLA endpoint (owner: BI, issue #143).

The portal's "Test as role" fails with SSO, so the role is applied with the XMLA connection property
Roles=<role> as the service principal (workspace Contributor or above). Role Region BY must return only BY
rows from Carrier Recommendation and Delivery Risk; role All regions must return the same rows as no role.

Skipped unless SHOPPULSE_DAX_WORKSPACE is set (same env contract as test_kpis.py). Run with -s to see the output:

    python -m pytest tests/dax/test_rls.py -q -s
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DAX_WS = os.environ.get("SHOPPULSE_DAX_WORKSPACE")
pytestmark = pytest.mark.skipif(not DAX_WS, reason="set SHOPPULSE_DAX_WORKSPACE to test a deployed model")

CARRIER = "EVALUATE SUMMARIZECOLUMNS('Carrier Recommendation'[Region Code], \"rows\", COUNTROWS('Carrier Recommendation'))"
RISK = "EVALUATE SUMMARIZECOLUMNS(Customer[Region Code], \"rows\", COUNTROWS('Delivery Risk'))"


def _require_workspace_admin(secrets: dict[str, str]) -> None:
    """Applying Roles= over XMLA needs workspace Admin; skip (not fail) when the identity is not one."""
    requests = pytest.importorskip("requests")
    from azure.identity import ClientSecretCredential

    cred = ClientSecretCredential(secrets["AZURE_TENANT_ID"], secrets["AZURE_CLIENT_ID"], secrets["AZURE_CLIENT_SECRET"])
    fab = "https://api.fabric.microsoft.com/v1"
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next((w["id"] for w in requests.get(f"{fab}/workspaces", headers=h, timeout=60).json()["value"]
               if w["displayName"] == DAX_WS), None)
    if ws is None:
        pytest.skip(f"identity cannot see workspace {DAX_WS}")
    r = requests.get(f"{fab}/workspaces/{ws}/roleAssignments", headers=h, timeout=60)
    if not r.ok:
        pytest.skip(f"cannot read workspace roles ({r.status_code}); Admin is needed to apply an RLS role over XMLA")
    mine = [a["role"] for a in r.json().get("value", [])
            if a.get("principal", {}).get("servicePrincipalDetails", {}).get("aadAppId") == secrets["AZURE_CLIENT_ID"]]
    if "Admin" not in mine:
        pytest.skip(f"identity is {mine or 'not assigned directly'} on {DAX_WS}; workspace Admin is needed to apply an RLS role")


@pytest.fixture(scope="module")
def query():
    ps = shutil.which("pwsh")
    if not ps:
        pytest.skip("PowerShell 7 (pwsh) needed for the XMLA query helper")
    sys.path.insert(0, str(ROOT / "infra" / "ci"))
    from deploy import load_secrets

    secrets = {k: v for k, v in load_secrets(os.environ.get("SHOPPULSE_DAX_SECRETS")).items() if k.startswith("AZURE_")}
    env = {**os.environ, **secrets}
    _require_workspace_admin(secrets)

    def run(dax: str, role: str | None = None) -> dict[str, int]:
        cmd = [ps, "-NoProfile", "-NonInteractive", "-File", str(HERE / "xmla_query.ps1"),
               "-Workspace", DAX_WS, "-Model", "sm_shoppulse", "-Query", dax]
        if role:
            cmd += ["-Role", role]
        r = subprocess.run(cmd, check=False, env=env, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, f"XMLA query failed (role {role}): {r.stderr.strip()[:400]}"
        rows = json.loads(r.stdout)
        out = {}
        for row in rows:
            region, count = list(row.values())
            out[region or "(blank)"] = int(count)
        return out
    return run


@pytest.mark.parametrize("name,dax", [("Carrier Recommendation", CARRIER), ("Delivery Risk", RISK)])
def test_region_by_sees_only_by(query, name, dax):
    everything, by, allr = query(dax), query(dax, "Region BY"), query(dax, "All regions")
    print(f"\n{name}: rows per region\n  no role:     {everything}\n  Region BY:   {by}\n  All regions: {allr}")
    assert len(everything) > 1, "need rows in more than one region for the test to prove anything"
    assert "BY" in everything, "no BY rows in the data"
    assert set(by) == {"BY"}, f"Region BY returned other regions: {by}"
    assert by["BY"] == everything["BY"]
    assert allr == everything
