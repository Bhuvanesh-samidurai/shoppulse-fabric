# Rebuild ShopPulse on a new trial

Written 2026-12-14, commands checked against `dev` commit `6d52c45`. **Never tried end to end.** Expect 1 to 2 working days. Tick each step and note what differs. Detail: [D-platform.md](03-code-walkthrough/D-platform.md).

## 0. Keep these before the old trial ends

- [ ] GitHub repo pushed (`shoppulse-fabric`, and `shoppulse-office` if you want the office app)
- [ ] This handbook (commit it, or copy it somewhere safe)
- [ ] Olist dataset (`generator/data/raw`) or a Kaggle key to download it again
- [ ] Nebius API key (the Key Vault script cannot skip it)
- [ ] Screenshots and recordings of reports, app, lineage view, data agent
- Do not copy old `infra/secrets`; new identities get new secrets.

## 1. Accounts and tools

- [ ] Microsoft tenant with Fabric trial or capacity; Azure subscription with resource group `fabric_rg` (Key Vault; F2 for AI)
- [ ] You are Global Admin, Fabric Admin, Azure Owner, GitHub owner
- [ ] Install: Git, GitHub CLI (`gh auth login`), Azure CLI (`az login`, used by the bootstrap), Python 3.11, ODBC Driver 18, Node.js (app)

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r infra\ci\requirements.txt -r generator\requirements.txt
```

The Fabric CLI (`infra\bin\fab.cmd`) is optional and needs `pip install ms-fabric-cli`.

Then copy `infra/.env.example` to `infra/.env` and fill in `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` and `KAGGLE_KEY`). `generator.download` stops without them.

## 2. Change the hard-coded values first

| Value | Files |
|---|---|
| Tenant id and your login | `generator/onelake.py`, `capacity.py`, `schedule.py`, `infra/bootstrap/grant_read.py`, `keyvault.py` |
| Subscription and capacity | `generator/capacity.py`, `infra/bootstrap/keyvault.py` |
| Capacity name, GitHub repo, owner | `infra/bootstrap/bootstrap.ps1` (parameters), `.github/CODEOWNERS` |
| Dev workspace and Gold ids in the model | `fabric/bi/sm_shoppulse.SemanticModel`, `fabric/bi/parameter.yml` |
| Dashboard data source and database id | `fabric/bi/rtd_shoppulse.KQLDashboard`, `fabric/bi/parameter.yml`, `tools/gen_rtd.py`, `gen_report.py` |
| Item and connection ids | `fabric/data`: both eventstreams, KQL database properties, `pl_ml_scoring`, `udf_writeback/definition.json` |
| AI ids | `fabric/ai/parameter.yml`, data agent `datasource.json` |
| Key Vault address | `vl_shoppulse` (`key_vault_uri`) |
| Ids inside tests | `tests/ci/test_deploy_ai.py`, `tests/pipelines` |
| App ids | `fabric/bi/app` config and `.env.*.local` |

Find anything missed:

```powershell
git grep -n -E "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}" -- fabric generator infra tests
```

**Change both together:** the deploy swaps ids by matching the `find_value` text in `parameter.yml`. If you change an id in the model or dashboard but not there, the swap does nothing and Test and Prod point at Dev without any error.

Do not change the id namespace in `generator/replay.py` (it makes event ids) or the Azure role ids in `keyvault.py`.

**Order problem:** Dev item ids exist only after the first Dev deploy. Deploy once, look up the new ids, commit them, deploy again.

## 3. GitHub

- [ ] Branches `main` and `dev`, both protected
- [ ] Environments `test` and `prod`; you are required reviewer on `prod`

## 4. Identities and workspaces

```powershell
.\infra\bootstrap\bootstrap.ps1 -DryRun
```

```powershell
.\infra\bootstrap\bootstrap.ps1
```

Creates the group `sg-shoppulse-sp`, service principals, secrets in `infra/secrets` and GitHub, and 11 workspaces (data, BI and the five feature workspaces) with roles. **The AI workspaces and `sp-agent-ai` were added by hand.** The access check at the end may show red until step 5 is done.

## 5. Tenant settings

- [ ] Service principals can use Fabric APIs, and create workspaces (for `sg-shoppulse-sp`)
- [ ] Fabric Apps; User data functions
- [ ] Copilot, AI and data agent settings (F2 only)

Then check agent access:

```powershell
.\infra\bootstrap\bootstrap.ps1 -VerifyOnly
```

## 6. Key Vault

```powershell
.\.venv\Scripts\python.exe infra\bootstrap\keyvault.py
```

Enter the Nebius key and model when asked. A blank answer stops the script before anyone gets access to the secrets. Put the printed address into `vl_shoppulse`.

## 7. First deploy

- [ ] Merge to `dev`, or run the `deploy` workflow by hand **on branch `dev`** (on `main` it deploys Test and Prod)
- [ ] Watch: publish → DDL notebooks → smoke → refresh
- [ ] Update ids (step 2) and deploy again

## 8. Access

- [ ] Create `sp-agent-ai` by hand first; the script stops if it is missing

```powershell
.\.venv\Scripts\python.exe infra\bootstrap\grant_read.py --dry-run
```

```powershell
.\.venv\Scripts\python.exe infra\bootstrap\grant_read.py
```

- [ ] Grant read on `lh_ml` by hand (the script does not cover it)
- [ ] Run `grant_read.py` again after the first release: it skips Test lakehouses that are not deployed yet

## 9. Load data

Targets `dev`, `test` and `prod` sign in as you in the browser. Run one block at a time.

```powershell
.\.venv\Scripts\python.exe -m generator.download
```

```powershell
.\.venv\Scripts\python.exe -m generator.relocate --sample 0.05
```

```powershell
.\.venv\Scripts\python.exe -m generator.onelake --agent dev --what ref
```

```powershell
.\.venv\Scripts\python.exe -m generator.schedule run --notebook nb_ingest_ref --workspace shoppulse-data-dev
```

**Pick the dates:** timestamps are shifted by whole weeks, so the newest order falls 0 to 6 days before yesterday. Read the first and last `order_purchase_timestamp` from the generated order file. Replace the dates below; `--to` is not included.

```powershell
.\.venv\Scripts\python.exe -m generator.replay sql-load --agent dev --from 2025-01-01 --to 2025-02-01
```

```powershell
.\.venv\Scripts\python.exe -m generator.replay events --agent dev --from 2025-01-01 --to 2025-02-01
```

```powershell
.\.venv\Scripts\python.exe -m generator.schedule run --workspace shoppulse-data-dev
```

Then check `ops.run_log` and run the tests. Without the two variables the tests skip.

```powershell
$env:SHOPPULSE_IT_WORKSPACE = "shoppulse-data-dev"
```

```powershell
$env:SHOPPULSE_SECRETS_FILE = "infra\secrets\sp-agent-mgr.env"
```

```powershell
.\.venv\Scripts\python.exe -m pytest tests\integration -q
```

For Test and Prod use `--sample 1.0` and add `--dir generator\data\out\sample_1` to `onelake` and `replay`; their default folder is the 5% sample.

## 10. Machine learning

- [ ] Create by hand in the data workspace (a service principal cannot):
  - Experiments: `shoppulse-delivery-delay`, `shoppulse-demand-forecast` (the name the notebook uses today), `shoppulse-demand-forecast-v2` (planned rename), `shoppulse-reorder`
  - Models: `delivery_delay_purchase`, `delivery_delay_shipped`, `demand_forecast`
- [ ] Run the `ml-dev` workflow on `dev` with `train=true`
- [ ] Check row counts in `lh_ml`

## 11. Reports, dashboard, write-back

- [ ] Open `sm_shoppulse`, confirm the refresh; test "View as Region BY"
- [ ] Endorse Gold and the model; set the domain
- [ ] `udf_writeback`: check the `sqldbshop` connection, share with Execute
- [ ] `sqldb_shop`: add non-admin users to `wb_writer`
- [ ] Test `delivery_flag`, then `SELECT * FROM wb.delivery_flag` (in the SQL database, not the analytics endpoint)
- [ ] Activator rules and any mail connection: recreate by hand

## 12. Fabric App

```powershell
.\.venv\Scripts\python.exe fabric\bi\app\tools\export_fixtures.py infra\secrets\sp-agent-bi.env
```

Then in `fabric/bi/app`: `npm install`, `npm test`, `npx rayfin login`, `npx rayfin up --workspace <workspace>`.
Real saves also need an Entra app registration (see the app README).

## 13. AI (paid F2)

- [ ] Workspaces `shoppulse-feat-ai`, `shoppulse-ai-prod`; create `lh_ai`
- [ ] Shortcuts to Gold; run AI notebooks as yourself
- [ ] Publish `da_shoppulse` and ask one question

## 14. Release and finish

- [ ] PR `dev` → `main`; check Test; approve Prod
- [ ] Load Prod data; publish the data agent
- [ ] Switch schedules off; pause capacities; `npx rayfin logout`

## Problems we already hit

| Symptom | Cause and fix |
|---|---|
| Deploy fails at once | Capacity paused |
| Model refresh fails after deploy | Refresh ran before DDL; keep the order in `deploy.yml` |
| Report empty | Direct Lake not refreshed |
| `PERMISSION_DENIED` in MLflow | ML items not created by hand |
| ML items vanish after deploy | Not on the keep list in `deploy.py` |
| SQL queries show nothing | You are on the SQL analytics endpoint, not the SQL database |
| Agent cannot read files | Viewer is not enough; run `grant_read.py` |
| `fab.exe` blocked | Use `infra\bin\fab.cmd` |
