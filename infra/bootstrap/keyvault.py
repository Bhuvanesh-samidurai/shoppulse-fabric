"""Key Vault for runtime secrets of the Silver notebooks (issue #34). Idempotent; runs as Bhuvanesh.

    .venv\\Scripts\\python.exe infra\\bootstrap\\keyvault.py            # create / complete everything
    .venv\\Scripts\\python.exe infra\\bootstrap\\keyvault.py --rotate-nebius   # replace the Nebius key

What it does (browser sign-in, same cache as grant_read.py / generator.capacity):
1. Creates Key Vault `kv-shoppulse-<suffix>` in resource group fabric_rg, RBAC authorization, standard SKU.
2. Gives Bhuvanesh "Key Vault Secrets Officer" on the vault (Owner alone cannot write secrets).
3. Secrets (values never printed or stored anywhere else):
   - pseudo-salt-nonprod, pseudo-salt-test, pseudo-salt-prod: random 256-bit salts, created once and NEVER
     overwritten (a new salt would change every customer_pseudo_id).
   - nebius-api-key and nebius-model: typed by Bhuvanesh at the prompt.
4. "Key Vault Secrets User" per secret, least privilege:
   - pseudo-salt-nonprod: sp-agent-de1 (feature workspace), sp-ci-dev
   - pseudo-salt-test: sp-ci-test        - pseudo-salt-prod: sp-ci-prod
   - nebius-api-key, nebius-model: sp-agent-de1, sp-ci-dev, sp-ci-test, sp-ci-prod
Prints the vault URI for vl_shoppulse (key_vault_uri).
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
import time
import uuid

import requests
from azure.identity import InteractiveBrowserCredential, TokenCachePersistenceOptions

TENANT = "c830d8b6-3b34-4cf4-8b77-ada50aea1e53"
LOGIN_HINT = "bhuvi_fabric@buvanesh80outlook.onmicrosoft.com"
SUBSCRIPTION = "64c37a4a-37ac-4005-a18f-8922e8868fe4"
RESOURCE_GROUP = "fabric_rg"
VAULT = "kv-shoppulse-" + SUBSCRIPTION[:6]
ARM = "https://management.azure.com"
GRAPH = "https://graph.microsoft.com/v1.0"
SECRETS_OFFICER = "b86a8fe4-44ce-4948-aee5-eccb2c155cd7"
SECRETS_USER = "4633458b-17de-408a-b874-0445c86b69e6"
SALTS = ["pseudo-salt-nonprod", "pseudo-salt-test", "pseudo-salt-prod"]
READERS = {
    "pseudo-salt-nonprod": ["sp-agent-de1", "sp-ci-dev"],
    "pseudo-salt-test": ["sp-ci-test"],
    "pseudo-salt-prod": ["sp-ci-prod"],
    "nebius-api-key": ["sp-agent-de1", "sp-ci-dev", "sp-ci-test", "sp-ci-prod"],
    "nebius-model": ["sp-agent-de1", "sp-ci-dev", "sp-ci-test", "sp-ci-prod"],
}

cred = InteractiveBrowserCredential(tenant_id=TENANT, login_hint=LOGIN_HINT,
                                    cache_persistence_options=TokenCachePersistenceOptions(name="shoppulse-bootstrap"))
hdr = lambda scope: {"Authorization": "Bearer " + cred.get_token(scope).token}


def arm(method, path, body=None, api="2023-07-01"):
    r = requests.request(method, f"{ARM}{path}?api-version={api}", headers=hdr(f"{ARM}/.default"), json=body, timeout=120)
    return r


def principal_id(name=None):
    h = hdr("https://graph.microsoft.com/.default")
    if name is None:
        return requests.get(f"{GRAPH}/me", headers=h, timeout=60).json()["id"]
    v = requests.get(f"{GRAPH}/servicePrincipals", headers=h, params={"$filter": f"displayName eq '{name}'"}, timeout=60).json()["value"]
    if len(v) != 1:
        sys.exit(f"service principal {name}: found {len(v)}")
    return v[0]["id"]


def grant(scope, role, principal, kind):
    name = uuid.uuid5(uuid.NAMESPACE_URL, f"{scope}|{role}|{principal}")
    r = arm("PUT", f"{scope}/providers/Microsoft.Authorization/roleAssignments/{name}",
            {"properties": {"roleDefinitionId": f"/subscriptions/{SUBSCRIPTION}/providers/Microsoft.Authorization/roleDefinitions/{role}",
                            "principalId": principal, "principalType": kind}}, api="2022-04-01")
    if r.status_code not in (200, 201, 409):
        sys.exit(f"role assignment on {scope} failed: {r.status_code} {r.text[:300]}")


def secret_exists(uri, name):
    r = requests.get(f"{uri}secrets/{name}?api-version=7.4", headers=hdr("https://vault.azure.net/.default"), timeout=60)
    if r.status_code == 403:
        return None  # RBAC not propagated yet
    return r.status_code == 200


def put_secret(uri, name, value):
    for _ in range(30):  # role assignments take a few minutes to apply
        r = requests.put(f"{uri}secrets/{name}?api-version=7.4", headers=hdr("https://vault.azure.net/.default"),
                         json={"value": value}, timeout=60)
        if r.status_code == 200:
            return
        if r.status_code != 403:
            sys.exit(f"writing {name} failed: {r.status_code} {r.text[:200]}")
        time.sleep(15)
    sys.exit(f"writing {name}: still forbidden after 7 minutes (role assignment not applied yet); run again later")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rotate-nebius", action="store_true", help="ask for a new Nebius key and model even if they exist")
    a = ap.parse_args()

    rg = arm("GET", f"/subscriptions/{SUBSCRIPTION}/resourceGroups/{RESOURCE_GROUP}", api="2021-04-01").json()
    arm("POST", f"/subscriptions/{SUBSCRIPTION}/providers/Microsoft.KeyVault/register", api="2021-04-01")
    vault_path = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/{RESOURCE_GROUP}/providers/Microsoft.KeyVault/vaults/{VAULT}"
    v = arm("GET", vault_path)
    if v.status_code == 404:
        print(f"creating Key Vault {VAULT} in {rg['location']} ...")
        r = arm("PUT", vault_path, {"location": rg["location"], "properties": {
            "tenantId": TENANT, "sku": {"family": "A", "name": "standard"}, "enableRbacAuthorization": True,
            "enableSoftDelete": True, "softDeleteRetentionInDays": 7}})
        if r.status_code not in (200, 201):
            sys.exit(f"creating the vault failed: {r.status_code} {r.text[:300]}")
        for _ in range(30):
            v = arm("GET", vault_path)
            if v.status_code == 200 and v.json()["properties"].get("provisioningState") == "Succeeded":
                break
            time.sleep(10)
    uri = v.json()["properties"]["vaultUri"]
    print("vault:", uri)

    grant(vault_path, SECRETS_OFFICER, principal_id(), "User")
    for name in SALTS:
        state = None
        for _ in range(30):
            state = secret_exists(uri, name)
            if state is not None:
                break
            time.sleep(15)
        if state:
            print(f"{name}: exists, kept")
        else:
            put_secret(uri, name, secrets.token_hex(32))
            print(f"{name}: created")
    if a.rotate_nebius or not secret_exists(uri, "nebius-api-key"):
        key = getpass.getpass("Nebius API key (input hidden): ").strip()
        if not key:
            sys.exit("no key entered; nothing written")
        model = input("Nebius model name (e.g. meta-llama/Llama-3.3-70B-Instruct): ").strip()
        if not model:
            sys.exit("no model entered; nothing written")
        put_secret(uri, "nebius-api-key", key)
        put_secret(uri, "nebius-model", model)
        print("nebius-api-key, nebius-model: written")
    else:
        print("nebius-api-key: exists, kept (use --rotate-nebius to replace)")

    for name, readers in READERS.items():
        for sp in readers:
            grant(f"{vault_path}/secrets/{name}", SECRETS_USER, principal_id(sp), "ServicePrincipal")
        print(f"{name}: readable by {', '.join(readers)}")
    print(f"\nDone. key_vault_uri for vl_shoppulse: {uri}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
