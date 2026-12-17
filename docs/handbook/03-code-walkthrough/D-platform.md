# D: Platform code walkthrough

Part D covers the repo's platform code: CI and deploy scripts, the bootstrap scripts that create identities and workspaces, the GitHub workflows, the data generator, and the tests for those parts.

- Snapshot: commit `6d52c45`. Every file was read with `git show 6d52c45:<path>`. Nothing was checked out.
- Overview of the whole system: [../01-architecture.md](../01-architecture.md). This file does not repeat it.
- Labels: **(stated)** = the reason is in a code comment, README, docs or SPEC. **(inferred)** = my reasoning from the code. **Watch out** = possible bug or untested behaviour.
- Line references use `path#Lx-Ly`. Paths are relative to the repo root.
- Secrets, tenant ids, subscription ids, logins and workspace ids are not copied here. Read the file at the line given.

## How the parts connect

1. **Identity first.** `infra/bootstrap/bootstrap.ps1` creates the service principals, the secrets (agents get a file in `infra/secrets`, CI gets GitHub secrets) and the 11 workspaces. `grant_read.py` and `keyvault.py` add the read roles and the Key Vault.
2. **Deploy.** `.github/workflows/deploy.yml` calls `infra/ci/deploy.py` to publish `fabric/data`, `fabric/bi` and `fabric/ai`. Then `infra/ci/run_notebooks.py` runs the DDL notebooks and the smoke test. Then `deploy.py --refresh-only` refreshes the semantic models.
3. **Guards.** `.github/workflows/ci.yml` runs ruff, the unit tests, and `infra/ci/path_guard.py`, which checks that a branch only changes its owner's files (`infra/ci/ownership.yml`).
4. **Data feed.** `generator/download.py` gets Olist. `generator/relocate.py` turns it into German parquet. `generator/onelake.py` uploads the reference files. `generator/replay.py` sends shop rows (`sqlsink.py`) and events (`eventsink.py`) over a virtual clock (`live.py`). `stock.py` adds stock receipts. `inject.py` adds test anomalies. `e2e.py` compares what was sent with what arrived. `schedule.py` and `capacity.py` switch the micro-batch schedule and the F2 capacity on and off.
5. **Tests.** `tests/ci` tests the CI scripts without Fabric. `tests/integration` tests a deployed workspace and is skipped unless `SHOPPULSE_IT_WORKSPACE` is set.

---

## 1. infra/ci/deploy.py

**Purpose:** publish the three item folders to a Fabric environment with fabric-cicd, remove orphan items (not for feature workspaces or `ai`), and refresh semantic models. Used by CI and by agents for their own feature workspace.

**Inputs:** CLI flags `--env feat|dev|test|prod`, `--agent`, `--part`, `--secrets-file`, `--dry-run`, `--no-refresh`, `--refresh-only` (`infra/ci/deploy.py#L170-L182`). Credentials come from `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET` in the environment or in the secrets file. Item folders `fabric/data`, `fabric/bi`, `fabric/ai`.

**Outputs:** items published to the target workspace; orphan items deleted (dev, test, prod only); semantic models refreshed; a dry-run plan printed; exit code 0 or an exception.

### Walkthrough

- **Module docstring** (`infra/ci/deploy.py#L1-L22`). Gives the usage and the rules. (stated) The semantic model must be refreshed after publish because a Direct Lake model shows no data until it is framed (#69). (stated) CI publishes with `--no-refresh`, runs the DDL notebooks, then refreshes (#150), because a model can read tables that DDL creates. Feature deploys keep refresh-on-publish.
- **Constants** (`infra/ci/deploy.py#L34-L36`). `ROOT` is two folders above the script (repo root). `PARTS` and `AGENTS` are the allowed names.
- **KEEP_ITEMS and KEEP_REGEX** (`infra/ci/deploy.py#L38-L46`). These are the ML experiments and models that are created by hand. (stated) A service principal cannot create them, and the orphan clean-up would delete them (#153). The regex is anchored at both ends because fabric-cicd uses `re.match` (stated, `tests/ci/test_keep_ml_items.py#L25-L27`). Note the old experiment name on line 42. It is marked for removal once #155 is on dev.
- **parts_for** (`infra/ci/deploy.py#L49-L59`). Maps environment and agent to parts. `feat` gets `data` and `bi`, except agent `ai` which gets only `ai`. `prod` gets all three. `dev` and `test` never get `ai`. (stated #104, `infra/ci/deploy.py#L52-L54`.)
- **workspace_for** (`infra/ci/deploy.py#L62-L65`). Feature: `shoppulse-feat-<agent>`. Others: `shoppulse-<part>-<env>`. So `ai` in prod goes to `shoppulse-ai-prod`.
- **unpublishes** (`infra/ci/deploy.py#L68-L71`). Orphan clean-up is on only for dev, test and prod, and never for `ai`. (stated) `shoppulse-ai-prod` also holds items built by hand (`infra/ci/deploy.py#L69-L70`). (inferred) Feature workspaces are never cleaned so an agent cannot delete another agent's test items.
- **dry_run_plan** (`infra/ci/deploy.py#L74-L101`). Offline plan with no credentials. An item is any folder with a `.platform` file (`#L82`). For each `find_replace` rule in `parameter.yml` that has a target for this env, it counts the files whose path matches the item type and that contain the find value (`#L85-L99`). The prod job runs this first (`.github/workflows/deploy.yml#L91-L92`).
- **load_secrets** (`infra/ci/deploy.py#L104-L114`). Starts from the environment, then the secrets file overrides it. Exits if one of the three AZURE_ keys is missing. Only key names are printed. (stated) CI uses env vars, agents use a file (`#L3-L4`).
- **has_items** (`infra/ci/deploy.py#L117-L118`). True if the folder exists and holds a `.platform` file.
- **ARTEFACTS and stage** (`infra/ci/deploy.py#L121-L130`). Copies the folder to a temp directory without `__pycache__`, `*.pyc`, `.ipynb_checkpoints` and similar files. (stated, #13) A `.pyc` inside a notebook folder made Fabric reject the notebook. The deploy reads from the copy, so the source folder is not changed (`tests/ci/test_deploy_stage.py`).
- **refresh_semantic_models** (`infra/ci/deploy.py#L133-L150`). Lists the datasets of a workspace through the Power BI API and starts a full refresh of each. It polls up to 60 times, 5 seconds apart, then raises if the status is not `Completed`. (stated) This is the framing step from #69.
- **refresh_parts** (`infra/ci/deploy.py#L153-L155`). Only parts with a `*.SemanticModel` folder are refreshed. Test `tests/ci/test_deploy_order.py#L42-L44` confirms only `bi` has one.
- **workspace_id_by_name** (`infra/ci/deploy.py#L158-L165`). Looks up a workspace id by display name. Raises if not visible to the identity.
- **main** (`infra/ci/deploy.py#L168-L244`).
  - Parses arguments and requires `--agent` for `feat` (`#L181-L182`).
  - Filters parts by `--part` (`#L184-L186`).
  - Dry run prints the plan and returns before any credential is loaded (`#L187-L192`).
  - Imports `fabric_cicd` and `azure.identity` only after the dry-run check (`#L194-L200`).
  - `RUNNER_DEBUG=1` sets debug logging (`#L202-L203`).
  - `--refresh-only` refreshes the semantic models of the chosen parts and returns (`#L208-L213`).
  - Publish loop (`#L215-L243`). For each part: skip if no items; stage a copy; `publish_all_items`; delete orphans if allowed, excluding `KEEP_REGEX` (`#L232-L233`); refresh if the part has a semantic model and `--no-refresh` is off (`#L234-L235`). On any error it prints the common causes (capacity paused, missing role) and re-raises (`#L236-L243`). (stated, the hint text.)

### Watch out

- The refresh poll stops after 5 minutes (`#L143`). A longer refresh is reported as an error even if it finishes later (inferred).
- `workspace_id_by_name` reads only the first page of the workspace list (`#L162`). The other scripts that list workspaces do the same (inferred).
- Parts run one after another, and an exception stops the loop, so later parts are not tried (`#L215-L243`) (inferred).

---

## 2. infra/ci/path_guard.py

**Purpose:** fail a pull request whose branch prefix (for example `de1/`) changes files that prefix does not own (SPEC §4a).

**Inputs:** `--branch`, and either `--base` (git ref, diff is `base...HEAD`) or `--files`. Rules come from `infra/ci/ownership.yml`.

**Outputs:** one message line, the list of offending files, exit 0 or 1.

### Walkthrough

- **Docstring and constants** (`infra/ci/path_guard.py#L1-L19`). `UNRESTRICTED = {"me"}` (the owner may change anything). `RELEASE_BRANCHES = {"dev"}` (the release PR `dev` to `main` is allowed everything). `META_KEYS` are the non-agent keys `shared` and `protected`.
- **load_rules** (`infra/ci/path_guard.py#L22-L23`). Reads the YAML.
- **check** (`infra/ci/path_guard.py#L26-L47`). Order matters:
  1. A release branch passes (`#L28-L29`).
  2. The prefix is the part before the first `/` (`#L30`).
  3. The owner prefix passes (`#L31-L32`).
  4. An unknown prefix or a meta key fails (`#L33-L35`).
  5. Any changed file that matches `protected` fails unless the branch is `me/` (`#L40-L42`). (stated) Protected files are checked first so that an agent cannot change its own rules even if a pattern matches (`infra/ci/ownership.yml#L69-L70`).
  6. Every other file must match the agent's patterns plus `shared` (`#L43-L47`).
- **changed_files** (`infra/ci/path_guard.py#L50-L52`). Runs `git diff --name-only base...HEAD`. The three dots compare against the merge base, so only the branch's own changes count.
- **main** (`infra/ci/path_guard.py#L55-L66`). Calls `check` and prints the result.

### Watch out

- The check trusts the branch name (`.github/workflows/ci.yml#L68-L71` passes `head_ref`). Anyone who can open a PR from a branch named `de1/...` passes the convention check. (inferred) The real protection is branch protection and CODEOWNERS, which are not in this snapshot as settings.
- `fnmatch` `*` matches `/` too (`infra/ci/ownership.yml#L3`). So `generator/*` matches nested paths. This is intended, but it is broad (inferred).
- `me` without a slash fails (`#L30`) (inferred).

---

## 3. infra/ci/ownership.yml

**Purpose:** the path permissions per agent. It is data for `path_guard.py`. Changing it is a permissions change (`infra/ci/ownership.yml#L4`, stated).

### Walkthrough

- `mgr` (`#L7-L17`). CI, workflows, integration tests, the release docs, `parameter.yml` files, `vl_*` Variable Library, `nb_ops_*` notebooks, Environment items.
- `de1` (`#L20-L33`). Generator, `kql/`, pipeline tests, the ingest, silver and gold-load notebooks, and the Eventstream, DataPipeline, MirroredDatabase, Eventhouse, KQLDatabase, UserDataFunction and Reflex items.
- `de2` (`#L35-L42`). Contracts, `sql/`, contract tests, `docs/data-model.md`, the `nb_ddl_*` notebooks, Lakehouses and SQL Databases.
- `bi` (`#L44-L47`). `fabric/bi`, DAX tests, `docs/report-guide.md`.
- `ds` (`#L49-L58`). Only `pred_*` and `rec_*` contracts, `nb_ml_*` and `nb_eda_*` notebooks, MLExperiment and MLModel items, model cards, insights, ML tests.
- `ai` (`#L60-L63`). `fabric/ai`, `docs/ai`, `tests/ai`.
- `shared` (`#L65-L67`). `*/.gitkeep` for everyone.
- `protected` (`#L69-L76`). Only the owner may change the ownership file, CODEOWNERS, SPEC, CLAUDE.md, `.claude/`, and `infra/bootstrap/`.

### Watch out

- `infra/bootstrap/*` is protected, so no agent can change the scripts that create identities. Good, but `grant_read.py` and `keyvault.py` need owner sign-in anyway.
- `mgr` owns `fabric/*/parameter.yml` and `bi` owns `fabric/bi/*`, so a BI parameter change needs the manager (inferred overlap, not a bug).

---

## 4. infra/ci/run_notebooks.py

**Purpose:** run Fabric notebooks (or pipelines) one at a time in a workspace and fail if one fails. Used after each deploy for `nb_ddl_*` and `nb_ops_smoke`, and by `ml-dev` for chains.

**Inputs:** `--workspace` (display name), `--pattern` (fnmatch) or `--names` (comma list), `--item-type Notebook|DataPipeline`, `--secrets-file`, `--timeout-min` (default 20). Credentials from the environment or the secrets file via `deploy.load_secrets`.

**Outputs:** job runs in Fabric; printed status per item; exit 1 with a list of failed items.

### Walkthrough

- **Docstring** (`infra/ci/run_notebooks.py#L1-L9`). (stated) One at a time because F2 allows one Spark session (SPEC §4, as cited there).
- **Imports and constants** (`infra/ci/run_notebooks.py#L20-L24`). Reuses `load_secrets` from `deploy.py`. Maps item types to Fabric job types: Notebook to `RunNotebook`, DataPipeline to `Pipeline`.
- **Arguments** (`#L27-L36`). `--pattern` and `--names` are mutually exclusive and one is required.
- **Credential and token** (`#L38-L44`). `headers()` asks the credential for a fresh token on every call, because a long run outlives one token (stated in the code comment `#L43`).
- **Workspace and items** (`#L46-L51`). Finds the workspace by name, then lists the items of the item type. Exits if the workspace is not visible.
- **Choosing the items** (`#L52-L61`).
  - `--names`: exact display names, kept in the given order. A missing name exits with an error (`#L55-L57`). Use this for dependency chains.
  - `--pattern`: fnmatch, sorted by name, so `nb_ddl_10` runs before `nb_ddl_20` (`#L60-L61`).
- **No match** (`#L62-L64`). Prints a message and returns 0.
- **Run loop** (`#L66-L88`). For each item: start the job (`POST .../jobs/instances`), expect 202, read the `Location` header. Poll every 15 seconds until a final status or the deadline (`#L75-L81`). `TimedOut` is set if the deadline passes (`#L75`). Failure is recorded (`#L83-L85`). With `--names`, the loop stops on the first failure and prints what was not run (`#L86-L88`) (stated: a dependency chain).
- **Exit** (`#L90-L92`). Exits non-zero with the list of failed names.

### Watch out

- With no match the script returns 0 (`#L62-L64`). A renamed or missing notebook makes the DDL and smoke steps pass silently. This is untested (inferred).
- A `TimedOut` job keeps running in Fabric (inferred). The next step may start while it is still going.
- `Deduped` counts as a failure (`#L80`, `#L83`) (inferred: Fabric returns it when a run is already in progress).
- With `--pattern`, a failure does not stop the loop (`#L86` only checks `args.names`). All DDL notebooks run, then the script fails (inferred: the DDL is idempotent, so this is intended).
- Workspace lookup reads one page only (`#L47`) (inferred).

---

## 5. infra/ci/install_odbc.sh

**Purpose:** install Microsoft ODBC Driver 18 for SQL Server on an Ubuntu GitHub runner. Needed because the integration tests and the replayer use pyodbc. (stated, `infra/ci/install_odbc.sh#L2-L4`: the Test gate of release #158 failed without it.)

### Walkthrough

- `set -euo pipefail` (`#L6`). Stop on any error.
- Adds the Microsoft package repository only if it is not already in apt sources (`#L8-L11`). (stated) A second entry makes apt fail on `Signed-By` (`#L7`).
- `apt-get update`, then installs `msodbcsql18` and `unixodbc-dev` with `ACCEPT_EULA=Y` (`#L12-L13`).
- Checks that the driver is registered (`#L14`).

Used by `ci.yml#L41-L53` (proves the install on every PR), `deploy.yml#L58-L60` (Test job) and `ml-dev.yml#L41-L42`.

### Watch out

- The `curl` download goes to `/tmp` (`#L9`). Fine on a runner (inferred).
- The script needs `lsb_release` (`#L9`). This is on Ubuntu runners (inferred).

---

## 6. infra/ci/requirements.txt

**Purpose:** Python packages for the CI and deploy scripts.

- `fabric-cicd==1.4.0` (`#L1`). Pinned exactly. (stated, `tests/ci/test_keep_ml_items.py#L26`) The orphan regex is applied with `re.match` by this version, and the tests depend on that.
- `azure-identity>=1.19`, `requests>=2.32`, `pyyaml>=6.0`, `pytest>=8.0`, `pandas>=2.0` (`#L2-L6`). Lower bounds only.

### Watch out

- `pytest` and `pandas` are here for the test runs, not for deploy (inferred).

---

## 7. infra/bin/fab.cmd

**Purpose:** run the Fabric CLI from the repo's `.venv` without the blocked `fab.exe` launcher. (stated, `infra/bin/fab.cmd#L2-L3` and `infra/bootstrap/README.md#L37-L44`: Smart App Control blocks the pip launcher.)

### Walkthrough

- `"%~dp0..\..\.venv\Scripts\python.exe" -m fabric_cli.main %*` (`#L4`). The path is relative to the script, so the wrapper works from any folder in the repo. It runs the module `fabric_cli.main` with the arguments passed through.

### Watch out

- No requirements file in the snapshot installs the Fabric CLI package (`fabric_cli`). `infra/ci/requirements.txt` and `generator/requirements.txt` do not list it (inferred from a grep of the snapshot). A fresh `.venv` will not have the module until someone installs it. The rebuild guide does not say to (see the guide check below).

---

## 8. infra/bootstrap/bootstrap.ps1 (and README.md)

**Purpose:** create the Entra group, the 8 app registrations and service principals (5 agents and 3 CI), their secrets, the 11 Fabric workspaces on the capacity, and the workspace roles. Idempotent. (stated, `infra/bootstrap/bootstrap.ps1#L1-L16`.)

**Inputs:** parameters `-CapacityName` (default `fabcapacity1`), `-Repo`, `-SecretYears` (default 1), `-DryRun`, `-VerifyOnly` (`#L24-L30`). The signed-in `az` account (tenant admin). `gh` for GitHub secrets.

**Outputs:** the group; the apps and service principals; `infra/secrets/sp-agent-<x>.env` (git-ignored); GitHub repo and `prod` environment secrets; workspaces with roles. Writes no secret to the console.

### Walkthrough

- **Setup** (`infra/bootstrap/bootstrap.ps1#L32-L38`). Repo root, secrets folder, `az.cmd` location (falls back to the default SDK path, `#L35-L36`), Fabric API URL, group name.
- **Name lists** (`#L41-L43`). Agents `mgr de1 de2 bi ds`, CI `dev test prod`. `sp-agent-ai` is not in the list.
- **Workspace roles** (`#L46-L61`). An ordered map: each workspace to the roles of its principals. Feature workspaces give the agent Admin (and `mgr` Member on `de1` and `de2`). Dev and Test: CI is Member, agents are Viewer. Prod: CI is Admin only. (stated, `#L52-L58`: CI writes, DE agents read, BI and DS get item shares later.)
- **Helpers** (`#L63-L92`).
  - `Say` and `Plan` print messages; `Plan` says "would" in dry-run (`#L64-L65`).
  - `AzJson` runs `az` and throws if the exit code is not 0 (`#L67-L71`).
  - `Fabric` gets a Fabric token once and caches it (`#L73-L82`).
  - `FabricList` follows `continuationToken` (`#L84-L92`). This is the pagination that the Python scripts lack.
- **Who am I** (`#L94-L99`). Prints the tenant name and user from `az account show`. The tenant id is not hard-coded here.
- **Verify** (`#L101-L122`). For each agent secret file, gets a client-credentials token, lists the workspaces the agent sees, and compares with the expected names from the workspace table (`#L113-L114`). Red output with a hint about the tenant setting (`#L119`). (stated) The setting "Service principals can use Fabric APIs" must include the group (`#L119`).
- **VerifyOnly** (`#L124`). Runs only Verify, then returns.
- **Step 1: group** (`#L126-L133`). Creates `sg-shoppulse-sp` if missing.
- **GitHub secret names** (`#L135-L146`). Reads the existing repo and `prod` secret names. Sets `FABRIC_TENANT_ID` at repo level if missing (`#L144`).
- **Step 2 to 3: apps, service principals, secrets** (`#L148-L206`). For each of the 8 names:
  - creates the app if missing (`#L150-L156`) and the service principal (`#L159-L164`);
  - adds it to the group (`#L166-L169`);
  - agents: writes `infra/secrets/sp-agent-<x>.env` with the tenant id, client id and a new secret, once (`#L172-L189`). (stated `#L9`: git-ignored.) The file holds both `AZURE_*` and `FAB_*` names so both tools work.
  - CI: sets `FABRIC_CI_<ENV>_CLIENT_ID` and `_SECRET` as GitHub secrets, or as `prod` environment secrets for prod (`#L190-L205`).
- **Step 4: capacity and workspaces** (`#L208-L235`). Finds the capacity, throws if it is missing, and throws if it is not `Active` (`#L211-L216`). Creates each workspace on the capacity, or assigns an existing one to it (`#L218-L235`).
- **Step 5: roles** (`#L237-L255`). Adds a missing role or changes a wrong one (PATCH). Does not remove other roles (inferred).
- **Finish** (`#L257-L261`). Dry run stops here (`#L257`). Otherwise waits 60 seconds for new service principals to propagate (stated, `#L258`), then runs Verify.

### Watch out

- The group add call hides errors (`#L168`, `2>$null`). A failure here is silent (inferred).
- `gh secret list` errors are hidden (`#L140`). If `gh` is not signed in, the script sees no existing secrets and creates new CI credentials and overwrites the GitHub secrets (inferred). Check `gh auth status` first.
- In dry run, `$GroupId` stays unset when the group is missing (`#L129-L133`). The later membership check uses it (inferred: harmless in dry run).
- The AI workspaces and `sp-agent-ai` are not created here (`#L46-L61`). (inferred from the script and the bootstrap README's identity table.) But `grant_read.py` needs `sp-agent-ai` (see 9).
- Agent secrets expire after one year (`SecretYears` default 1, `#L27`; stated in `infra/bootstrap/README.md#L33`).

### infra/bootstrap/README.md (summary)

Documents the same flow. The useful parts: the prerequisites (`#L7-L13`), the output table of where each secret goes (`#L27-L31`), the rule that the Fabric CLI runs through `fab.cmd` (`#L37-L44`), and the verified read matrix for Dev on 2026-11-25 (`#L56-L62`). That matrix matches `grant_read.py` `MATRIX` (see 9).

---

## 9. infra/bootstrap/grant_read.py

**Purpose:** give the agents OneLake read access on Dev and Test lakehouses, as in the SPEC §4a matrix, by adding one `AgentRead` data access role per lakehouse. Idempotent. Never touches Prod. (stated `#L1-L5`.)

**Inputs:** an interactive browser sign-in as the owner (`#L40-L41`, cached under the shared token cache name). `MATRIX` (`#L24-L32`). The service principals in Entra (looked up by name).

**Outputs:** `PUT` of the lakehouse's data access roles. Prints `ok`, `would set` or `set` per lakehouse.

### Walkthrough

- **Constants** (`infra/bootstrap/grant_read.py#L18-L21`). Tenant, owner login hint, Fabric API, role name `AgentRead`. Hard-coded values (see the rebuild guide, step 2).
- **MATRIX** (`#L23-L32`). The read column of SPEC §4a (stated, `#L23`). Dev: bronze for mgr, de1, de2; silver adds ds; gold adds bi and ai. Test: all lakehouses for mgr, de1, de2, ds and bi (no ai). Keep it in sync with SPEC; a change is a permissions change (stated).
- **main: sign-in and lookups** (`#L35-L43`). Gets Fabric and Graph tokens from the same credential.
- **Service principal ids** (`#L45-L52`). For each name in the matrix, looks up exactly one service principal by display name. Exits if the count is not 1 (`#L50-L51`). This is why `sp-agent-ai` must exist before the script runs (`#L28`).
- **Workspace ids** (`#L54`). Maps workspace names to ids.
- **Loop over workspaces** (`#L55-L58`). Refuses any name ending in `-prod` (`#L56-L57`). The matrix has no prod entries, so this is a guard only.
- **Loop over lakehouses** (`#L59-L63`). Lists the workspace's Lakehouse items. A lakehouse not deployed yet is skipped with a note (`#L61-L63`) (stated: re-run after the next release).
- **Current roles** (`#L64-L68`). Reads the current roles. `others` keeps every other role (for example `DefaultReader`), with only `name`, `decisionRules` and `members` (`#L66`) (stated: other roles are kept, `infra/bootstrap/README.md#L48`).
- **Compare** (`#L67-L76`). Compares the sorted object ids of the `AgentRead` members with the wanted ones. Equal means `ok` and skip (`#L71-L73`). This is the idempotency.
- **Write** (`#L77-L84`). Builds an `AgentRead` role with one decision rule: Permit, Path `*`, Action `Read` (`#L78-L80`). Members are the service principals with the owner's tenant. PUT `others` plus the new role. Exits on error.
- **End** (`#L85-L86`).

### Watch out

- No lakehouse `lh_ml` in the matrix (`#L24-L32`). The rebuild guide tells the reader to add `DefaultReader` on `lh_ml` by hand. Nothing in this repo does that (see the guide check).
- `others` drops any field of the existing roles other than `name`, `decisionRules` and `members` (`#L66`) (inferred: unknown fields may be lost on PUT).
- The `-prod` guard can never trigger with this matrix (inferred).
- The script exits before any change if `sp-agent-ai` is missing (`#L50-L51`).

---

## 10. infra/bootstrap/keyvault.py

**Purpose:** create the Key Vault `kv-shoppulse-<6 chars of subscription>` in `fabric_rg` (RBAC, standard, soft delete 7 days), write the pseudo-salts once, ask the owner for the Nebius key and model, and grant each secret to the identities that read it. (stated, `infra/bootstrap/keyvault.py#L1-L17`.)

**Inputs:** browser sign-in as the owner (shared cache). The owner types the Nebius key and model at the prompt (`#L135-L140`). The service principals must already exist (`#L59-L66`).

**Outputs:** the Key Vault, four secrets (three salts and the Nebius pair), role assignments, and the vault URI printed for `vl_shoppulse` (`#L119`, `#L151`).

### Walkthrough

- **Constants** (`infra/bootstrap/keyvault.py#L31-L39`). Tenant, login hint and subscription are hard-coded (see the guide check, fix 2). Vault name is built from the first six characters of the subscription id (`#L35`) (inferred: a new subscription gets a new vault name). Resource group `fabric_rg`. Two built-in Azure role ids for Secrets Officer and Secrets User (`#L38-L39`). Do not change these.
- **SALTS and READERS** (`#L40-L47`). Three salts. Readers: non-prod salt for `sp-agent-de1` and `sp-ci-dev`, test salt for `sp-ci-test`, prod salt for `sp-ci-prod`. Nebius key and model for de1 and the three CI identities. (stated `#L5-L16`.) No AI reader is listed (inferred: the AI track does not use these secrets in this snapshot).
- **Helpers** (`#L54-L94`).
  - `arm` calls Azure Resource Manager (`#L54-L56`).
  - `principal_id` returns the owner's id or one service principal's id, exits if not exactly one match (`#L59-L66`).
  - `grant` creates a role assignment with a name made from scope, role and principal (`uuid5`), so it is the same each run; 409 counts as done (`#L69-L75`).
  - `secret_exists` returns None on 403 (`#L78-L82`). (stated `#L81`: the RBAC role has not propagated yet.)
  - `put_secret` retries 30 times, 15 seconds apart, on 403 (`#L85-L94`). (stated `#L86`: role assignments take minutes.)
- **Vault** (`#L102-L120`). Reads the resource group (`#L102`), registers the Key Vault provider (`#L103`), creates the vault if 404 (`#L106-L111`), waits until `Succeeded` (`#L113-L117`), prints the URI (`#L118-L119`).
- **Owner role** (`#L121`). Gives the owner Secrets Officer, because Owner alone cannot write secrets (stated `#L8`).
- **Salts** (`#L122-L133`). For each salt: wait until the vault can say whether it exists (`#L124-L128`). Keep it if it exists (`#L129-L130`). Otherwise write 32 random bytes as hex (`#L132`). (stated `#L9-L10`: never overwrite, a new salt would change every `customer_pseudo_id`.)
- **Nebius** (`#L134-L146`). Asks only if the key is missing or `--rotate-nebius` is set (`#L134`). The key is read hidden (`#L135`). Exits if the key or the model is blank (`#L136-L140`). Writes both (`#L141-L142`).
- **Readers** (`#L147-L150`). For each secret, grants Secrets User to each reader service principal, then prints the list.
- **Finish** (`#L151`). Prints the vault URI again.

### Watch out

- The script needs the resource group `fabric_rg` to exist. `rg['location']` is read without a check (`#L102`, `#L107`) (inferred: a missing group raises a KeyError).
- A blank Nebius answer exits at `#L137` or `#L140`, before the readers are granted at `#L147-L150`. On a first run, skipping Nebius therefore leaves the salts unreadable by the CI identities. The script has no skip option, so the reader has to enter a key. (inferred from the code order.)
- If the secret check returns None (RBAC not yet applied), `not secret_exists(...)` is true (`#L134`), so the script asks for the Nebius key again (inferred).
- Nothing creates the Nebius model default. The script asks for the model name (`#L138`).

---

## 11. .github/workflows/ci.yml

**Purpose:** on every pull request and on push to `dev` and `main`: lint, contract YAML check, unit tests, ODBC driver check, and the path guard.

**Triggers:** `pull_request` and `push` to `dev` and `main` (`.github/workflows/ci.yml#L3-L7`).

### Walkthrough

- **checks job** (`.github/workflows/ci.yml#L10-L39`).
  - Python 3.11 with a pip cache keyed on the two requirements files (`#L14-L20`).
  - Installs ruff and both requirements files (`#L21-L22`).
  - `ruff check .` (`#L23-L24`). Config in `ruff.toml`.
  - Parses every `contracts/**/*.yml` as YAML (`#L25-L37`).
  - `pytest tests -q || [ $? -eq 5 ]` (`#L38-L39`). Exit code 5 means "no tests collected", which is allowed (stated in the comment).
- **odbc-driver job** (`#L41-L53`). Proves the ODBC driver installs on the runner and that pyodbc lists it (stated, `#L42-L43`, issue #160). No Fabric connection and no secrets.
- **path-guard job** (`#L55-L71`). Only on pull requests (`#L57`). Fetches full history (`#L61-L62`) so the diff works. Runs `path_guard.py` with the head branch name and the base branch (`#L68-L71`). (stated, `#L56`: SPEC §4a.)

### Watch out

- The unit-test step also collects `tests/integration`. Those tests skip without the workspace variable (inferred from `tests/integration/test_layers.py#L29-L30`).
- Exit code 5 is tolerated everywhere, so an empty test selection passes (inferred: intended).
- The path guard uses the branch name, see 2.

---

## 12. .github/workflows/deploy.yml

**Purpose:** deploy to Dev on push to `dev`, to Test on push to `main`, then to Prod after approval. (stated, `#L3-L5`.)

**Triggers** (`#L7-L14`). Push to `dev` or `main` when `fabric/**`, `infra/ci/**` or the workflow itself changes. Also manual `workflow_dispatch`. A manual run starts the job that matches the branch: `dev` runs the dev job, `main` runs the test and prod jobs.

**Concurrency and permissions** (`#L16-L21`). One run per branch at a time, and a running deploy is not cancelled (`#L18`) (inferred: cancelling a half-finished deploy is unsafe). Token has `contents: read` only (inferred: least privilege).

### Walkthrough

- **dev job** (`#L24-L44`). Runs only on `dev` (`#L25`). Secrets map to the Dev CI identity (`#L27-L30`). Steps:
  1. checkout, Python 3.11, install requirements (`#L32-L36`);
  2. `deploy.py --env dev --no-refresh` (`#L37-L38`);
  3. `run_notebooks.py --pattern "nb_ddl_*"` (`#L39-L40`);
  4. smoke test `nb_ops_smoke` (`#L41-L42`);
  5. `deploy.py --env dev --refresh-only` (`#L43-L44`).
- **test job** (`#L46-L74`). Runs only on `main` (`#L47`). Uses the `test` GitHub environment (`#L49`). Installs the ODBC driver (`#L58-L60`) and pyodbc (`#L61`). Then publish (no refresh), DDL, smoke, refresh (`#L62-L69`). Then the integration tests against `shoppulse-data-test` (`#L70-L74`). The comment says the step had no workspace before 2026-12-11 and skipped every test (`#L71`) (stated).
- **prod job** (`#L76-L100`). Needs the test job (`#L78`) and runs in the `prod` environment, which has a required reviewer (`#L80`, stated). Steps: offline plan (`#L91-L92`), publish to data, bi and ai workspaces with no refresh (`#L93-L94`), DDL (`#L95-L96`), smoke (`#L97-L98`), refresh (`#L99-L100`).

### Watch out

- The prod job runs no integration tests after the deploy. The gate is the Test job (inferred).
- The `test` GitHub environment is used (`#L49`) but the rebuild guide does not list it (see the guide check).
- Workspace names are hard-coded in the steps (for example `#L37`, `#L62`, `#L93`). A renamed workspace needs an edit here (inferred).
- The order publish, DDL, smoke, refresh is locked by `tests/ci/test_deploy_order.py`. (stated `#L1` of that test: #150.)

---

## 13. .github/workflows/ml-dev.yml

**Purpose:** a manual run that trains the DS models in Dev and fills `lh_ml`. (stated, `#L3-L5`.) Order: loads, layer tests, features, training, the scoring pipeline twice, then the `lh_ml` integration tests. Never touches Test or Prod.

**Inputs** (`#L7-L17`). `load` (default false): run the Silver and Gold loads first. `train` (default true): run features and training.

### Walkthrough

- **Concurrency** (`#L19-L21`). One ml-dev run at a time.
- **dev job** (`#L26-L67`). Runs only on `dev` (`#L28`), up to 300 minutes (`#L30`). Dev CI identity (`#L31-L34`) and `WS` set to the Dev data workspace (`#L35`).
  - ODBC driver and pyodbc (`#L41-L43`).
  - Silver and Gold loads, one at a time, in order (`#L44-L48`), only if `load` is set.
  - Layer integration tests (`#L49-L54`). `continue-on-error: true`, so they are evidence and do not block training (stated `#L49`).
  - Features and training, in order (`#L55-L59`), only if `train` is set.
  - `pl_ml_scoring` run 1 (`#L60-L61`) and run 2 (`#L62-L63`). The comment says the row counts must not change between runs (`#L62`).
  - `lh_ml` integration tests (`#L64-L67`). Not allowed to fail silently, because no `continue-on-error`.

### Watch out

- The comment "row counts must not change" (`#L62`) is not checked by any step. Run 2 only runs the pipeline. The `test_ml_outputs.py` tests check that the overwrite tables hold one run, which is partial cover (inferred).
- The job only runs on `dev` (`#L28`). Dispatching from another branch skips it without an error (inferred).
- The Silver and Gold chain assumes Bronze is loaded (`#L11` stated: "after a Bronze backfill, #139").

---

## 14. .github/CODEOWNERS, pull request template, issue templates

- **CODEOWNERS** (`.github/CODEOWNERS#L1-L2`). The owner reviews everything that reaches `main` (stated `#L1`). The effect needs branch protection that requires code-owner review (inferred: that setting is not in the repo). The file is protected in `ownership.yml#L72`.
- **Pull request template** (`.github/pull_request_template.md#L1-L14`). Starts with `Closes #`, then what changed, how it was tested (pytest, a feature-workspace run, an idempotent re-run for pipelines), contract impact, and manual steps for the owner. (stated: CLAUDE.md asks for the same `Closes #<n>`.)
- **agent-task.yml** (`.github/ISSUE_TEMPLATE/agent-task.yml#L1-L35`). Label `type:task`. Required fields: owner dropdown (`#L8-L10`, includes "me (manual)"), scope (described as the paths allowed to change, `#L22`), acceptance criteria. Optional: parent and dependencies.
- **stakeholder-requirement.yml** (`.github/ISSUE_TEMPLATE/stakeholder-requirement.yml#L1-L31`). Label `type:requirement`. Required: the business question and acceptance criteria. Priority P1 to P3 (`#L25-L30`).

---

## 15. ruff.toml and .gitignore

### ruff.toml

- `extend-exclude` (`ruff.toml#L1-L13`). Nine notebook files that use `%run` are excluded, because Fabric resolves only the literal magic line (stated `#L1-L2`). `tests/pipelines/test_silver_lib.py` checks that the rest parse (stated).
- `[lint.per-file-ignores]` (`#L15-L17`). `F821` (undefined name) is ignored for all Fabric notebooks, because Fabric injects `spark`, `notebookutils` and others at run time (stated `#L15`).

Watch out: the exclude list is manual. A new `%run` notebook fails `ruff check` until it is added (inferred). The `F821` ignore also hides real undefined names in notebooks (inferred trade-off).

### .gitignore

- Secrets: `.env`, `infra/.env`, `*.env.local`, `infra/secrets/` (`.gitignore#L1-L3`, `#L16`).
- Caches and venv: `__pycache__/`, `*.pyc`, `.venv/`, `.pytest_cache/`, `.ruff_cache/` (`#L4-L8`).
- Data: `/data/`, `generator/data/`, `*.csv`, `*.parquet`, `mlruns/` (`#L9-L13`).
- Local settings: `.claude/settings.local.json` (`#L15`).

Watch out: `*.csv` ignores every new CSV. `tests/pipelines/fixtures/anomaly_injections.csv` is tracked, and `replay.py` appends to it by default (`generator/replay.py#L207`). New CSV files need `git add -f` (inferred).

---

## 16. generator package: __init__.py, requirements.txt, README.md

### __init__.py

**Purpose:** shared paths and the `.env` reader.

- Paths (`generator/__init__.py#L4-L7`). `ROOT` is the repo root. `DATA`, `RAW` and `OUT` are under `generator/data`, which is git-ignored.
- `load_env` (`#L10-L19`). Reads `KEY=VALUE` lines from `infra/.env`. Skips comments and empty values. Values are not printed (stated `#L11`). Used by `download.py` for the Kaggle key.

Watch out: quotes around values are not removed (inferred).

### requirements.txt

Packages: `pandas`, `pyarrow` (parquet), `pyyaml`, `kaggle` (download), `six` (inferred: a kaggle dependency), `azure-identity` (sign-in), `azure-storage-file-datalake` (OneLake upload), `pyodbc` (SQL writes), `azure-eventhub` (events). Lower bounds only (`generator/requirements.txt#L1-L9`).

Watch out: the Kaggle client changed its credential format (`generator/download.py#L5-L6`, stated). Keep `kaggle` current.

### README.md

The README is the design document for the generator (stated). Read it with the code. It explains the relocation table, the SQL and event paths, the checkpoint and the capacity-pause test, the order lifecycle, the stock rules and the micro-batch schedule.

Watch out (README versus code):

- The README says SQL connect retries for up to 4 minutes (`generator/README.md#L54`). That is the default of `SqlSink` (`sqlsink.py#L98`), used by `sql-load`. The live `run` uses 60 seconds (`replay.py#L227`).
- The README's sample command uses `--agent de1` and sends events from the window 2024-12-01 to 2025-02-01 (`README#L72`), while the SQL example uses a different window (`README#L42`). They are examples from one run, not a fixed range.
- The README names the Eventstreams `es_wms` and `es_carrier` (`README#L78`, `#L141`). The Fabric items are `es-wms` and `es-carrier` (`fabric/data/es-wms.Eventstream/.platform#L5`). The code uses the hyphen names (`generator/eventsink.py#L19`), so the code is right and the docs are wrong.
- "sinks are built in the next issue" (`README#L136`) is out of date. The sinks exist.

---

## 17. generator/download.py

**Purpose:** fetch the Olist dataset from Kaggle into `generator/data/raw` (`#L15`).

**Inputs:** Kaggle credentials from `infra/.env` (`KAGGLE_API_TOKEN`, or `KAGGLE_USERNAME` with `KAGGLE_KEY`), and `--force` on the command line.

**Outputs:** eight CSV files in `generator/data/raw`.

### Walkthrough

- **Docstring** (`generator/download.py#L1-L7`). Usage, where the credentials come from, and that the old REST path returns 404 now (stated `#L6`).
- **EXPECTED and is_downloaded** (`#L15-L24`). The eight file names. Downloaded only if all eight exist.
- **download** (`#L27-L47`).
  - Skips if already downloaded and not forced (`#L28-L30`).
  - Loads the `.env` values and copies the Kaggle keys into the process environment only (`#L31-L34`). (stated `#L34`: never written anywhere.)
  - Exits if no usable credentials exist (`#L35-L36`).
  - Imports the Kaggle package late, because it reads credentials on import (`#L37-L38`, stated).
  - Authenticates, downloads and unzips the dataset (`#L40-L43`).
  - Checks that all eight files exist (`#L44-L46`).
- **CLI** (`#L50-L51`). `--force` is read straight from `sys.argv`.

Watch out: a partial download with the names changed would be caught by the check (`#L44-L46`). Nothing else validates the content (inferred).

---

## 18. generator/capacity.py

**Purpose:** show, pause or resume the Fabric capacity `fabcapacity1` as the owner. Agents have no rights on the capacity. (stated, `#L5-L7`.)

**Inputs:** `status | pause | resume` on the command line. Browser sign-in as the owner (shared cache, `#L5`).

**Outputs:** the state printed. Pause uses `suspend`, resume uses `resume` (`#L53-L55`).

### Walkthrough

- **Constants** (`generator/capacity.py#L16-L18`). The full ARM path of the capacity and the API version. Hard-coded (see the guide check).
- **_headers** (`#L21-L30`). Creates a browser credential with the shared cache name and returns an ARM bearer header.
- **state** (`#L33-L34`). Reads the capacity state.
- **change** (`#L37-L45`). Calls suspend or resume. If the call does not return 200 or 202 and the state is not already the target, exits (`#L40-L41`). Polls every 10 seconds until the target state or 300 seconds (`#L42-L45`). Returns the last state seen.
- **CLI** (`#L48-L57`). Dispatch on the first argument; unknown commands exit with a usage message.

Watch out:

- On timeout, `change` returns the last state without an error, so the exit code is 0 (inferred: `#L43-L45`).
- `_headers()` is called for every call, so the browser credential is re-created each time. The token cache makes this quiet (inferred).

---

## 19. generator/relocate.py

**Purpose:** turn the 8 Olist CSVs into German shop tables (parquet) with the exact contract columns, plus reference tables. (stated, `#L1-L8`.)

**Inputs:** `generator/data/raw` (downloaded if missing, `#L200-L201`). Options `--sample` (0 < x ≤ 1, default 0.05), `--target-date` (default yesterday UTC), `--out`.

**Outputs:** one parquet per table, `ref_geography_de`, `ref_category_translation`, `ref_holiday_de`, and `_manifest.json` (row counts only). Folder `generator/data/out/sample_<x:g>` (`#L203`), so 0.05 gives `sample_0.05` and 1.0 gives `sample_1`.

### Walkthrough

- **Docstring** (`generator/relocate.py#L1-L17`). The rules (SPEC §2, stated).
- **Constants** (`#L39-L42`).
  - `BRL_TO_EUR = 0.25` (fixed rate, stated in the README).
  - `REDUCED_VAT_CATEGORIES` (`#L40`): Portuguese category names for books and food. 7% VAT, others 19%. (stated, README).
  - `PAYMENT_TYPE` (`#L41`). Boleto becomes `klarna_invoice`, debit card becomes `sepa_debit`, others are kept (stated README table).
- **COLUMNS** (`#L44-L54`). Exact column list and order per table. (stated: matches `contracts/bronze/shop_*.yml` and `sql/01_shop_oltp.sql`, tested in `tests/pipelines`.)
- **in_sample** (`#L57-L58`). Takes a hash of the order id, modulo 10000, below `fraction × 10000`. So the sample keeps whole orders, stable across runs (stated `#L16`).
- **vat_rate and eur** (`#L61-L66`). VAT per category. Euro amounts are BRL times 0.25, rounded to cents.
- **week_shift** (`#L69-L71`). Whole weeks, so the weekday pattern survives (stated `#L15`). The shift lands the newest purchase on the latest date of the same weekday, between 0 and 6 days before the target (inferred from the arithmetic).
- **read_raw** (`#L74-L80`). Reads the eight CSVs. The zip-code prefixes are read as text, so leading zeros survive (inferred).
- **relocate** (`#L83-L182`).
  - Target defaults to yesterday in UTC (`#L84`) (stated in README: "the newest order is yesterday").
  - Samples orders by hash (`#L85`) and parses the timestamp columns (`#L86-L87`).
  - Computes the shift from the sampled orders (`#L88`) and adds it to the five timestamp columns (`#L89-L90`).
  - Keeps the items, payments and reviews of the sampled orders (`#L91-L98`). Keeps customers, products and sellers that these orders reference, so the foreign keys hold (`#L99-L101`) (stated `#L16`).
  - Geography (`#L104-L114`). Each customer and seller zip prefix gets a deterministic city and synthetic postcode from `place_for` (`geography.py`). Customer `created_at` is the first order, `changed_at` the same (inferred CDC column). Vendor id equals seller id.
  - Orders (`#L117-L125`). Warehouse from the customer's region (`warehouse_for`, stated README). Currency `EUR`. `changed_at` is the latest of the four milestone timestamps (inferred).
  - Materials (`#L127-L135`). VAT per category. Integer columns become nullable integers (inferred: pandas needs this for missing values).
  - Order items (`#L137-L144`). Olist prices are gross BRL. `net_price` = gross EUR divided by (1 + VAT) (stated README). Unknown products get 19% (`#L138`) (inferred).
  - Payments (`#L146-L151`). Type mapping (`PAYMENT_TYPE`). `changed_at` is the order purchase time (inferred).
  - Reviews (`#L153-L158`). `changed_at` is the answer time if present, else creation time (inferred).
  - Column selection (`#L160-L164`). Each table in the contract column order.
  - Reference data (`#L166-L181`). `ref_geography_de`: unique postcodes from customers and vendors plus the warehouse sites, with coordinates and Bundesland name (`#L166-L175`). `ref_category_translation`: Olist's English name with the German name from `categories_de.py` (`#L176-L180`). `ref_holiday_de` from `holidays.py` (`#L181`).
- **write** (`#L185-L189`). One parquet per table, and a manifest with the sample, the rate, the time and row counts.
- **main** (`#L192-L207`). Checks the sample range (`#L198-L199`), downloads if needed, relocates, writes, prints row counts.

### Watch out

- The shift is computed from the sampled orders (`#L88`). A 5% sample and the full set can have different newest orders, so their shifts differ. The Dev and Test data are then not on the same dates (inferred).
- `datetime.now` decides the target date (`#L84`, `#L195`). A rerun on another day moves every timestamp. The SQL MERGE then updates the rows in the database (inferred). Pass `--target-date` to keep runs reproducible.
- The manifest has no date range (`#L185-L189`). To know the dates, read the parquet (see guide check).
- Categories without a German name become empty (`#L179`) (inferred). `categories_de.py` has 71 entries.

---

## 20. generator/geography.py

**Purpose:** a deterministic German place for each Olist zip prefix. Real cities, population-weighted, synthetic 5-digit postcodes inside the city's range. (stated, `#L1-L5`.)

### Walkthrough

- **REGIONS** (`generator/geography.py#L11-L19`). Bundesland code to name, macro region and warehouse (HAM, DOR, MUC). The warehouse split is stated in SPEC §2 (cited in the comment on `#L11`).
- **CITIES** (`#L21-L52`). Name, Bundesland, postcode range, population in thousands, latitude and longitude. Used as weights.
- **WAREHOUSE_SITES** (`#L54-L57`). Three sites with fixed postcodes. (stated: the same postcodes as the silver warehouse seed in `nb_ddl_30_silver`, which I did not check, outside scope.)
- **Cumulative weights** (`#L59-L64`). The running total of populations.
- **_h** (`#L67-L68`). A stable number from a SHA-256 hash of `salt|key`. Salts `city` and `plz` keep the two choices independent (inferred).
- **city_for** (`#L71-L77`). Picks the city whose cumulative range contains a hash modulo the total. Population-weighted (stated docstring `#L72`).
- **place_for** (`#L80-L84`). Postcode = range start + hash modulo range width, five digits (`#L83-L84`). Stated in the docstring: a given postcode may not exist (`#L4-L5`).
- **warehouse_for** (`#L87-L88`). Returns the warehouse of a Bundesland.

Watch out: the postcodes can be real-looking but not real addresses (stated). This is not a bug.

---

## 21. generator/categories_de.py

**Purpose:** German names for the 71 Olist product categories. (stated `#L1-L5`.)

### Walkthrough

- Keys are Olist's English category names, typos kept (`#L3`), so the lookup in `relocate.py#L179` matches the source.
- One dictionary, `CATEGORY_DE`, lines 8-80.

Used by `relocate.py#L177-L179`. Also referenced by `docs/data-model.md`, `tests/contracts/test_writeback.py` and `tests/pipelines/test_generator.py` (outside this part).

Watch out: an unmapped name becomes empty (inferred, `relocate.py#L179`). Coverage is checked by a test outside this part.

---

## 22. generator/holidays.py

**Purpose:** German public holidays for `ref_holiday_de`, 2016 to 2030 (`#L40-L47`). National holidays for every year, plus common regional ones. (stated, `#L1-L5`.) The Easter rule matches `gold.dim_date` (stated `#L4`).

### Walkthrough

- **REGIONAL** (`#L11-L18`). Regional holiday, its rule (a fixed date or an offset from Easter), and the Bundesländer that observe it. For example, Reformationstag in nine Länder.
- **easter** (`#L21-L30`). Computes Easter Sunday for a year with a closed-form integer formula. (inferred: this is the standard anonymous Gregorian algorithm.)
- **national** (`#L33-L37`). Nine national dates: New Year, Good Friday (Easter minus 2), Easter Monday (plus 1), 1 May, Ascension (plus 39), Whit Monday (plus 50), 3 October, two Christmas days.
- **holiday_rows** (`#L40-L47`). Builds one row per date and scope, sorted by date and scope.

Watch out: the table covers 2016 to 2030 only (inferred). Dates outside that range get no holiday row.

---

## 23. generator/onelake.py

**Purpose:** upload the reference parquet files to a lakehouse's `Files/landing/ref` folder in OneLake. (stated, docstring `#L1-L9`.)

**Inputs:** `--agent` (one of `mgr de1 de2 bi ds dev test prod`, `#L25`), `--what ref` (only option, `#L68`), `--dir` (default `generator/data/out/sample_0.05`, `#L69`).

**Outputs:** three files in `lh_bronze.Lakehouse/Files/landing/ref/` of the target workspace (`#L58`, `#L75`).

### Walkthrough

- **Docstring** (`#L1-L9`). Usage. (stated `#L7-L8`: an agent's upload uses its own service principal, so it can write only to its feature workspace.)
- **Targets** (`#L22-L30`). `SHARED` maps `dev`, `test`, `prod` to their data workspaces. (stated `#L22-L24`: no agent may write to those. They sign in as the owner until a replayer identity exists.) `workspace()` returns the shared workspace or `shoppulse-feat-<target>` (`#L29-L30`).
- **credential** (`#L33-L49`). Shared targets use the owner's browser sign-in with the shared cache (`#L34-L42`). Agents use `infra/secrets/sp-agent-<target>.env` (`#L43-L49`). The file is read line by line, lines starting with `#` are skipped, and the file must exist (`#L46-L47`). It is created by `bootstrap.ps1`.
- **upload** (`#L52-L62`). Creates a Data Lake client on the OneLake endpoint. The file system is the workspace name. Each file goes to `<lakehouse>.Lakehouse/Files/<target_dir>/<name>` with `overwrite=True` (`#L58-L61`), so a re-upload replaces the file.
- **main** (`#L65-L76`). Checks the three files exist (`#L71-L74`), exits with a hint to run `relocate` first, uploads, prints each path.

Watch out:

- The `--agent` choices include `test` and `prod`, which use the owner's sign-in (`#L25`, `#L34`). That is allowed by the code. The docstring warns Test and Prod uploads "are decided in #26" (`#L8`), which is out of date (inferred).
- The env reader does not strip quotes or handle `export` lines (inferred).
- For Test and Prod use `--dir generator\data\out\sample_1`. The default is `sample_0.05` (`#L69`).

---

## 24. generator/replay.py

**Purpose:** the replayer. Turns relocated shop rows and order-driven events into a live stream for one environment. Commands: `sql-load`, `events`, `run`. (stated, `#L1-L16`.)

**Inputs:** `--agent` (`TARGETS` from `onelake.py`), `--from` and `--to` for the windowed commands, `--start` or `--resume`, `--speed`, `--minutes`, `--tick`, `--dir` (default `sample_0.05`), and the `--inject` options.

**Outputs:** MERGE into `sqldb_shop` (SQL), events to the Eventstreams, a checkpoint file (`run`), a JSON summary on stdout.

### Walkthrough

- **Module docstring** (`#L1-L16`). Data flow and the idempotency rule (stated `#L13-L14`: event_id = uuid5 of order, item and type, so restarts and replays create no duplicates). F2 rule (stated `#L16`).
- **Constants** (`#L27-L30`).
  - `NS` (`#L27`). The uuid5 namespace for all event ids. (inferred) Changing it changes every event id, so replays after a change would duplicate rows downstream.
  - `CARRIERS` and `CARRIER_WEIGHTS` (`#L28-L29`). Carrier list per macro region and the weights (stated: the README's "DHL, DPD, Hermes weights").
  - `DELAY_REASONS` (`#L30`).
- **_u** (`#L33-L35`). A deterministic number between 0 and 1 from a text key (stated `#L34`: same replay, same events).
- **event_id** (`#L38-L39`). uuid5 of the joined parts.
- **carrier_for** (`#L42-L48`). Picks a carrier by a weighted cumulative choice using `_u` of the order id. Falls back to the first carrier.
- **Event** (`#L51-L58`). A frozen dataclass: stream (`wms` or `carrier`) and the payload dict. `ts` is the payload `event_ts`.
- **order_events** (`#L61-L111`). Builds all WMS and carrier events for one order from its real Olist timestamps.
  - Skips canceled, unavailable and created orders, and orders without approval (`#L70-L71`) (inferred: they never shipped).
  - `wms()` helper (`#L74-L77`) sets the event id from order, item and kind.
  - Latest pick time is 30 minutes before handover (`#L79`) (inferred).
  - For each item (`#L80-L86`): PICK between 1 and 6 hours after approval, capped at the latest pick (`#L82`) (stated README timing table); PACK 10 to 60 minutes after the pick (`#L84`); SHIP at handover (`#L85-L86`).
  - No handover: return the WMS events only (`#L88-L89`).
  - Carrier choice and tracking id (`#L90-L91`). Tracking id is `JJD` plus 14 hex characters of the SHA-1 of the order id (inferred: deterministic).
  - Late flag (`#L92`) when delivered is after the estimated date. Delay reason picked from the list (`#L93`).
  - `car()` helper (`#L95-L98`) sets the carrier event id from order, `carrier` and status.
  - Carrier statuses: LABEL_CREATED 5 minutes before handover; PICKED_UP at handover; IN_TRANSIT 4 to 12 hours later; OUT_FOR_DELIVERY 2 to 6 hours before delivery, not before handover plus 30 minutes (`#L100-L104`); DELIVERED at the delivery time (`#L106`) (stated README timing table).
  - Returns (`#L107-L110`). A one-star order is returned in 40% of cases (stated README), 5 to 14 days after delivery, with one RETURN_RECEIPT per item (stated).
- **EventstreamSink stub** (`#L114-L119`). A class that raises `NotImplementedError`. It is never used, because `main()` imports the real class from `eventsink.py` (`#L219`, `#L252`). Its docstring says the endpoint partition key is `order_id`, which the real class does not set (see `eventsink.py`). Dead code, stale comment.
- **order_window** (`#L123-L137`). Orders purchased in `[start, end)` plus the customers, products, sellers, items, payments and reviews they reference (stated `#L124`). `--to` is exclusive.
- **window_events** (`#L140-L153`). For each order in the window, builds its events. Uses the customer's postcode and macro region (`REGIONS`), and the review score for returns.
- **feature_sqldb** (`#L156-L169`). Finds the agent's workspace, then the SQL database item `sqldb_shop`, and returns its server name, database name and the credential. Used by `sql-load`, `run` and `e2e`.
- **main** (`#L172-L269`).
  - Three subcommands (`#L182-L207`). Agent choices are `TARGETS`, so `dev`, `test` and `prod` are allowed.
  - `--inject` checks (`#L210-L214`). It refuses `dev`, `test` and `prod`, and needs warehouse, time and factor.
  - Reads seven parquet tables (`#L216-L217`).
  - `run` (`#L218-L249`). Starts from the checkpoint with `--resume` (`#L223`). Connects SQL with a 60-second retry budget (`#L227`) and the Eventstream sink (`#L228`). The inject transform (`#L231-L238`) runs once over the event list. The run summary is printed. The exit code is 2 if the run stopped (`#L249`) (stated in README: exit code 2).
  - `events` (`#L250-L262`). Builds the window's events and sends them. Prints counts.
  - `sql-load` (`#L263-L269`). Connects SQL with the default retry budget of 240 seconds (`sqlsink.py#L98`), writes the window, prints counts.

### Watch out

- `sql-load --agent dev` is valid (see the guide check). It writes to the Dev database with the owner's browser sign-in (`onelake.py#L33-L42`), and it uses `sample_0.05` unless `--dir` says otherwise.
- `events` sends no stock receipts. `window_events` does not add them (`#L140-L153`), while `live.run` does (`live.py#L127-L129`) (inferred). A batch of events sent this way can drive stock negative.
- The live run's SQL retry budget is 60 seconds (`#L227`). The README says 4 minutes (`README#L54`), which is only true for `sql-load`.
- The stub class at `#L114-L119` is dead code.
- `--inject-log` defaults to a tracked fixture CSV (`#L207`). See `.gitignore`.

---

## 25. generator/sqlsink.py

**Purpose:** write relocated shop rows into `sqldb_shop` with a MERGE per table. Idempotent. (stated, `#L1-L9`.)

**Inputs:** a DataFrame per table (`write`), server and database names, and a credential.

**Outputs:** rows merged in SQL; a count of INSERT and UPDATE per table.

### Walkthrough

- **Docstring** (`#L1-L9`). Auth is the running identity's token. Per table: a staging table and one MERGE. Matched rows are updated only when a value differs. Parent-first order keeps foreign keys valid. The database pauses with the capacity and `connect()` retries (stated).
- **Imports and ORDER** (`#L12-L20`). `COLUMNS` comes from `relocate.py`, so the column list has one source. `ORDER` is parent first.
- **KEYS** (`#L21-L22`). Primary key per table.
- **SQL_TYPES** (`#L23-L33`). Staging column types. (stated: mirror `sql/01_shop_oltp.sql`.)
- **merge_sql** (`#L36-L46`). The MERGE on the key. It updates only when the staged row differs (`WHEN MATCHED AND EXISTS (... EXCEPT ...)`, `#L42`). Inserts unmatched rows (`#L44`). `OUTPUT $action` gives the INSERT or UPDATE count (`#L45`).
- **_convert** (`#L49-L60`). Converts a value to the Python type for its SQL type: decimals rounded to the column scale (`#L52-L53`), ints (`#L54-L55`), datetimes truncated to milliseconds (`#L56-L57`), dates (`#L58-L59`), text (`#L60`).
- **to_rows** (`#L63-L68`). Turns the DataFrame into tuples; missing values become None.
- **input_sizes** (`#L71-L94`). Explicit pyodbc parameter types per column (stated `#L72-L73`: a NULL in the first row made pyodbc guess VARCHAR for a numeric column).
- **SqlSink.__init__** (`#L98-L101`). Batch size 2000 and a 240-second retry budget.
- **connect** (`#L103-L120`). Asks the credential for a database token, packs it in the driver's access-token attribute (`#L113`), and connects with ODBC Driver 18. On failure, waits (10 seconds, doubling, up to 60) until the budget is used, then raises a message that mentions a paused capacity (`#L115-L120`) (stated docstring `#L8`).
- **write** (`#L122-L140`). Skips an empty table. For each batch of 2000: drop and create `#staging`, bulk insert the rows, run the MERGE, read the actions (`#L137-L138`), commit (`#L139`). Returns the counts.
- **write_all** (`#L142-L143`). Writes the tables in `ORDER`.
- **close** (`#L145-L147`).

### Watch out

- Each batch commits on its own (`#L139`). A failure leaves earlier batches and tables in place. The README accepts this (`README#L52`, stated). A re-run completes the rest.
- The live replay uses a 60-second connect budget (`replay.py#L227`). The default is 240.
- `_convert` truncates datetimes to milliseconds (`#L57`) (inferred: matches the SQL precision).
- Decimals go through a float (`#L53`). Rounding is applied after conversion (inferred: low risk for cents).
- There is no rollback inside a failed batch (inferred).

---

## 26. generator/eventsink.py

**Purpose:** send WMS and carrier events to the two Eventstream custom endpoints with the Event Hub protocol. (stated, `#L1-L9`.)

**Inputs:** a workspace name, a credential, and a list of `Event` objects (`send`).

**Outputs:** events sent in batches; a count per stream; a list of destinations resumed.

### Walkthrough

- **Docstring** (`#L1-L9`). The endpoint connection string is fetched at run time and kept only in memory (stated). Duplicates are removed downstream by event id (stated). Payloads match the contract minus the metadata columns (stated).
- **API and STREAMS** (`#L18-L19`). `es-wms` and `es-carrier`, which are the Eventstream item names (`fabric/data/es-wms.Eventstream/.platform#L5`).
- **_json_default** (`#L22-L31`). Turns dates, pandas timestamps and numpy scalars into JSON values.
- **encode** (`#L34-L35`). Compact JSON.
- **endpoint_connection** (`#L38-L47`). Finds the workspace, the Eventstream by name, its `CustomEndpoint` source in the topology, and the connection string (`#L45-L47`) (stated: kept in memory only). Returns the connection string and the Event Hub name.
- **resume_paused_destinations** (`#L50-L66`). After a capacity pause, Eventstream sources come back `Running` but destinations stay `Paused`. This resumes each paused destination with `WhenLastStopped` so the retained events are delivered (stated `#L51-L53`; verified in #28 per the docstring).
- **EventstreamSink.__init__** (`#L70-L77`). Resumes paused destinations first (`#L73`), then creates one producer per stream.
- **send** (`#L79-L102`). Groups events by stream, creates a batch, adds each event sorted by time (`#L91-L93`). When a batch is full, sends it and starts another (`#L93-L98`). Sends the last batch (`#L100-L101`). Returns the counts.
- **close** (`#L104-L106`).

### Watch out

- `resume_paused_destinations` resumes every paused destination in the workspace, not only `es-wms` and `es-carrier` (`#L57-L60`) (inferred). It also runs on every `events` call.
- The partition key is not set. Order comes from `event_ts` and `event_id` (`#L80-L81`, stated). This contradicts the stub docstring in `replay.py#L115-L116`.
- An event larger than one batch would raise (inferred from `#L93-L98`).
- A failed send is not retried here. The live replay's checkpoint covers it (`live.py`).

---

## 27. generator/live.py

**Purpose:** the live replayer's clock, tick logic and checkpoint. (stated, `#L1-L17`.)

**Inputs:** the relocated tables, the SQL sink, the event sink, the agent, a start time, speed, run length and tick length.

**Outputs:** SQL and events sent each tick; a checkpoint file `generator/data/state/<agent>.json` (`#L29`); a summary dictionary.

### Walkthrough

- **Constants** (`#L29-L30`). The state folder and the four order milestones.
- **header_snapshot** (`#L33-L49`). The order headers as they looked at a virtual time: milestones after that time become NULL (`#L36-L37`). The status is derived: created, approved, shipped, delivered (`#L38-L44`). Terminal statuses (canceled, unavailable) are kept (`#L45-L46`) (stated docstring `#L34`, README `#L113`). `changed_at` is the latest milestone (`#L48`).
- **tick_rows** (`#L52-L63`). The SQL rows for the window `[start, end)`: the orders purchased in the window and their parents (`#L54`). Headers with a milestone in the window get the snapshot at the window end minus one microsecond (`#L55-L60`). Reviews created in the window for orders bought before the end (`#L61-L62`).
- **preload_rows** (`#L66-L90`). (stated `#L67-L71`, issue #49.) Before a fresh replay starts, MERGEs the orders bought before the start whose later milestones or reviews fall at or after it, as they looked just before the start. Also merges their customers, products (including the products of opening balances) and sellers, so the first events find their parents.
- **with_receipt_products** (`#L93-L103`). Adds the products of this tick's `GOODS_RECEIPT` events to the SQL rows (`#L97-L102`). (stated `#L94-L96`: a receipt can arrive a day before a product's first order.)
- **tick_events** (`#L106-L107`). Events with time in `[start, end)`.
- **load_checkpoint and save_checkpoint** (`#L110-L118`). The checkpoint holds the virtual time, the save time and the last tick's stats. The file is written with the `STATE` folder created if needed.
- **run** (`#L121-L160`).
  - Builds all events once: order events plus stock receipts (`#L127-L129`) (stated `#L124-L126`).
  - If `opening` (a fresh start): adds opening receipts at the start time, and merges the preload rows (`#L130-L136`). This `write_all` is outside the `try` below.
  - Applies the inject transform, if any, once (`#L137-L138`).
  - Loop until the wall-clock minutes are used (`#L142`). Sleeps one tick (`#L143`). Virtual end = start plus elapsed wall time × speed (`#L144`).
  - Builds the SQL rows and events for `[vt, end)` (`#L145-L146`), writes SQL, then sends the events (`#L147-L149`). If either fails, logs and returns with `stopped: True` and does not save a checkpoint (`#L150-L152`) (stated `#L13-L14`).
  - Otherwise saves the checkpoint at the new end (`#L154`), updates the totals (`#L155-L157`), logs a tick line (`#L158`), and moves the window (`#L159`).
  - Returns the totals, `stopped`, and the checkpoint (`#L160`).

### Watch out

- The `write_all` in the opening step (`#L134`) is outside the `try` (`#L147`). An error there propagates and is not logged as a stop (inferred). `replay.main` closes the sinks in `finally` (`replay.py#L242-L247`).
- The KQL hot path can see a replayed window twice (stated `#L15-L16`). Queries must count distinct event ids.
- A tick where SQL succeeds and events fail leaves the SQL merged. Resuming resends the window, which the MERGE tolerates (stated `#L13-L15`).
- `tick_rows` loads the full header table on every tick (`#L55`) (inferred: slow on large data, fine on the sample).
- The events list covers the whole data set up front (`#L129`), so memory grows with the sample (inferred).

---

## 28. generator/stock.py

**Purpose:** add `GOODS_RECEIPT` events so that stock on hand per warehouse and product never goes negative. A simple (s, S) policy. (stated `#L1-L19`.)

**Inputs:** the WMS events (order-driven PICK, PACK, SHIP, RETURN_RECEIPT).

**Outputs:** receipt events (opening stock, replenishment, expedited, emergency), and on-hand snapshots.

### Walkthrough

- **Constants** (`#L28-L30`). `ORDER_UP_TO = 6` (S) and `REORDER_POINT = 1` (s) (stated README `#L177-L178`). `SIGN` gives the stock effect per event type: receipts and returns add, picks and adjustments subtract, pack and ship do nothing (`#L30`).
- **_receipt** (`#L33-L36`). A GOODS_RECEIPT event with id uuid5 of warehouse, material, `GOODS_RECEIPT` and the receipt number (stated `#L13-L14`).
- **stock_events** (`#L39-L77`). Runs per warehouse and product (`#L47`).
  - Sorts the moves by time, with additions first at the same instant (`#L48`).
  - Opening stock of 6 units one day before the first move (`#L57`).
  - For each move (`#L59-L71`):
    - if a replenishment has arrived by this time, adds it (`#L61-L63`);
    - if the move would make stock negative, first uses the pending order (expedite, `#L64-L68`), then if still negative creates an emergency receipt (`#L69-L70`), both one minute before the move;
    - applies the move (`#L71`).
  - If stock is at or below the reorder point and nothing is pending, orders up to 6 with a lead time of 1 to 3 days, deterministic by `_u` (`#L72-L74`).
  - A pending order left at the end is received (`#L75-L76`).
- **with_stock** (`#L80-L82`). The order events and the receipts, sorted by time.
- **on_hand** (`#L85-L92`). Sum of signed quantities per warehouse and product for events before a time.
- **opening_events** (`#L95-L103`). One opening-balance receipt per pair with positive stock at the start time (stated `#L16-L17`: a replay that starts mid-history needs the opening balance).

### Watch out

- The receipt numbers depend on the order of events for each pair (`#L47-L49`). Any change to the order event list changes the receipt ids (inferred).
- Injected PICK events are added after this runs (`live.py#L129-L138`), so injected spikes can drive stock negative (inferred). The clean-environment test (`tests/integration/test_layers.py#L117-L120`) would catch it only in a clean environment.
- `STOCK_ADJUST` is in `SIGN` but never produced here (inferred).

---

## 29. generator/inject.py

**Purpose:** inject test anomalies into PICK events of one warehouse: a spike (extra picks) or a drop (fewer picks). Pure functions, plus a CSV log. (stated, `#L1-L12`.)

**Inputs:** the event list, the kind, the warehouse, the start time, the factor, and the length in minutes.

**Outputs:** a new event list and one log row. The log row is appended to a CSV.

### Walkthrough

- **Constants** (`#L23-L24`). Log columns and a 6-hour baseline window.
- **_picks** (`#L27-L28`). PICK events of one warehouse.
- **baseline_per_min** (`#L31-L35`). Mean distinct PICK orders per minute in the 6 hours before the start (stated `#L32`).
- **inject** (`#L38-L70`).
  - Validates the kind, minutes and factor (`#L40-L47`): spike needs factor above 1; drop needs factor from 0 to below 1.
  - Calculates the window end, takes the picks, the baseline, and starts the log row (`#L48-L54`).
  - Drop (`#L55-L59`): removes the window's picks whose deterministic number is at or above the factor. So about `factor` of them stay (stated `#L9`). Returns the list without them.
  - Spike (`#L60-L70`): extra picks per minute = ceiling of max(baseline, 1) × (factor − 1) (`#L60`). Each synthetic pick copies a real pick as template (`#L61`, stated: looks like any other pick). Ids come from the window, not the clock, so replays are identical (stated `#L11`). Returns the merged list sorted by time.
- **append_log** (`#L73-L80`). Appends one row to the CSV, writing the header first if the file is new (stated: the detector test reads this log, `#L10`).

### Watch out

- The default log path is a tracked CSV under `tests/pipelines/fixtures` (`replay.py#L207`). The `.gitignore` rule for `*.csv` applies (see 15).
- The `ts` value of a synthetic pick is 30 seconds into each minute (`#L64`) (inferred).

---

## 30. generator/e2e.py

**Purpose:** check that what the replayer should have sent for a window is in the feature workspace: SQL, the Bronze mirror, the KQL hot path, and the Bronze event tables. With `--silver`, also Silver. Exit 1 on any mismatch. (stated, `#L1-L10`.)

**Inputs:** the agent, `--from`, `--to`, `--dir`, `--silver`, `--opening`.

**Outputs:** one `OK` or `BAD` line per check and a JSON window line.

### Walkthrough

- **expected** (`#L29-L37`). Recomputes the expected counts from the parquet files: orders and items in the window, WMS and carrier events in the window, plus opening receipts if `--opening` (`#L34-L35`). Uses the same functions as the replayer, so it checks the deployed system against the generator.
- **lakehouse_queries** (`#L40-L60`). T-SQL for the Bronze mirror of orders and the two event tables, using distinct event ids (`#L44-L49`). With `--silver`, adds Silver order, line, status-difference, movement and shipment counts (`#L50-L59`). (stated `#L41-L43`: no deltalake, because Smart App Control blocks its native library, #52.)
- **refresh_sql_endpoints** (`#L63-L75`). Asks the SQL analytics endpoints to refresh their metadata and waits until done or 180 seconds (stated `#L64`: they lag behind Delta tables, especially after a capacity resume).
- **actual** (`#L78-L121`).
  - Queries the SQL database: orders, items, and future milestones in the window (`#L83-L96`).
  - Finds the workspace and lakehouses (`#L99-L102`), refreshes the endpoints (`#L103`).
  - Queries the Bronze lakehouse endpoint with the lakehouse queries (`#L104-L111`).
  - Queries the KQL database with `count_distinct(event_id)` (`#L113-L120`). The comment says `dcount` is an estimate and this is exact (`#L117`) (stated).
- **main** (`#L124-L157`). Runs `expected` and `actual`, compares the pairs in `checks` (`#L136-L153`), prints each line, returns 1 if any check fails.

### Watch out

- `expected` replays the whole data set to find the window (`#L34`) (inferred: slow on the full set).
- `future milestones` must be 0 (`#L139`). The check is only meaningful after a live run (inferred).
- The `lh_bronze` lookup uses the dictionary directly (`#L104`). A missing lakehouse raises a KeyError (inferred).

---

## 31. generator/schedule.py

**Purpose:** turn the 15-minute micro-batch schedule of `nb_silver_microbatch` (or the daily scoring pipeline) on or off, or run a notebook once now and wait. Fabric keeps schedules outside Git, so a deploy leaves them as they are. (stated, `#L9-L10`.)

**Inputs:** the action (`on`, `off`, `status`, `run`), `--workspace`, `--secrets-file` (agent) or owner sign-in, `--minutes`, `--hours`, `--item`, `--at`, `--days`, `--notebook`.

**Outputs:** the schedule created, patched or disabled; the run result; JSON on `status`.

### Walkthrough

- **Docstring** (`#L1-L15`). Usage examples. (stated `#L11`: F2 rule, only while live data runs, and every schedule has an end time.) (stated `#L12-L14`: the scheduled run uses the identity that created it.)
- **Constants** (`#L26-L30`). The Fabric API, the default notebook, and the two items: `microbatch` (notebook, every N minutes) and `scoring` (pipeline, daily).
- **daily_body** (`#L33-L38`). A daily schedule at a UTC time, from now for N days, with the end time set (stated `#L34`).
- **schedule_body** (`#L41-L45`). A cron-type schedule every N minutes, from now for N hours.
- **_headers** (`#L48-L65`). With a secrets file, loads the client-credential identity via `deploy.load_secrets` (inserting `infra/ci` into the path, `#L50-L52`). Otherwise the owner's browser sign-in (`#L56-L64`).
- **run_once** (`#L68-L83`). Starts the notebook (`#L72`), polls every 15 seconds up to 60 minutes (`#L77-L81`), returns 0 only for `Completed` (`#L83`).
- **main** (`#L86-L130`).
  - Arguments (`#L88-L96`).
  - Finds the workspace and the item (`#L98-L108`). For `run` the item is a notebook (`#L104-L106`).
  - `run` (`#L109-L110`) starts the notebook once and waits.
  - `status` (`#L111-L115`) prints the schedules or "no schedule".
  - `off` (`#L116-L122`) disables every enabled schedule (PATCH with `enabled: false`).
  - `on` (`#L123-L129`) builds the body, patches the first existing schedule or creates one, and prints the end time.

### Watch out

- `on` changes only the first schedule (`#L124`) (inferred: others stay as they are).
- `_headers()` is called on each poll in `run_once` (`#L79`), so the owner's sign-in is re-created often (inferred: cached, but unnecessary work).
- `Deduped` counts as a failure (`#L80`, `#L83`) (inferred).
- The schedule is set with the identity that creates it (stated `#L12-L14`). Turning it off with a different identity may fail to see it (inferred).

---

## 32. tests/ci (CI unit tests, no Fabric)

### test_deploy_ai.py

Purpose: checks the `fabric/ai` target rules (issue #104). (stated `#L1`.)

- Target rules (`tests/ci/test_deploy_ai.py#L19-L28`). `ai` goes only to `feat` (for agent `ai`) and to `prod`; never to `dev` or `test`. Other agents get `data` and `bi`.
- Orphan rule (`#L31-L34`). Prod never unpublishes `ai`. Other parts do.
- Parameter rules (`#L37-L40`). Every rule in `fabric/ai/parameter.yml` has only a `prod` target and no Dev workspace name.
- Rules match the repo (`#L43-L47`). Every find value occurs in an item of its type, so a renamed item fails the test.
- No Dev reference reaches Prod (`#L50-L63`). Replaces the prod values in a copy of the text, then checks that no Dev workspace name or Dev id is left.
- Dry-run plan (`#L66-L75`). Checks the plan names the prod target, says `unpublish orphans: no`, and shows the Gold swap for prod.

Watch out: a Dev workspace id is hard-coded at `#L15`. On a new tenant the check no longer means what it says (inferred). The `SRC_WS` assertion (`#L73`) depends on the exact text in `fabric/ai/parameter.yml`.

### test_deploy_order.py

Purpose: the #150 order. (stated `#L1`.)

- For each of dev, test and prod, the publish step (no refresh) comes before the DDL step, which comes before the refresh (`tests/ci/test_deploy_order.py#L25-L31`).
- No plain deploy step exists (`#L32-L34`). A plain deploy step would refresh before the DDL.
- Test job: the refresh runs before the integration tests (`#L37-L39`).
- Only `bi` has a semantic model in prod, and feature `ai` has none (`#L42-L44`).

Watch out: the test reads the workflow YAML (`#L12`), so editing the workflow can break it. That is the point.

### test_deploy_stage.py

Purpose: `stage()` drops build artefacts and keeps item files. (`tests/ci/test_deploy_stage.py#L8-L22`.) Checks the source folder is unchanged (`#L23`).

### test_keep_ml_items.py

Purpose: the orphan clean-up keeps the hand-created ML items and only those. (stated `#L1`, #153, #156.)

- `TRANSITION` (`tests/ci/test_keep_ml_items.py#L13-L16`). Two names kept for a transition, each with a reason.
- `NAME_PATTERNS` (`#L17-L22`). Regex patterns that find ML names in the notebooks: experiment constants, inline experiment names, registered model names, and the stage table in the delivery training notebook.
- `kept` (`#L25-L27`). The same match fabric-cicd uses (stated `#L26`).
- `code_names` (`#L30-L32`). Collects the names from `fabric/data/nb_ml_*` notebooks.
- Tests: kept names match (`#L35-L36`); nothing else is kept (`#L39-L42`); every name used by code is kept (`#L45-L50`, sanity floor of six names); every kept name is used or in transition (`#L53-L55`); the unpublish call passes the regex (`#L58-L61`).

Watch out: at this snapshot `nb_ml_demand_train.Notebook` still sets the experiment to `shoppulse-demand-forecast` (`fabric/data/nb_ml_demand_train.Notebook/notebook-content.py#L32`), not the `-v2` name. The `-v2` name is kept as a transition (`#L15`). The guide's advice on this is in the guide check.

### test_path_guard.py

Purpose: cases for `path_guard.check`. (`tests/ci/test_path_guard.py#L1-L51`.)

- Agents inside their own paths pass (`#L14-L19`).
- Agents outside their paths fail (`#L22-L28`), including `.claude/` files.
- The owner (`me/`) and the release branch `dev` pass everything (`#L31-L33`).
- An unknown prefix (`feature/`, `main`, `shared/`) fails (`#L36-L39`).
- Protected files: only `me/` may change them (`#L42-L47`).
- `.gitkeep` is shared (`#L50-L51`).

Watch out: these tests only cover names, not the branch-name trust issue (see 2).

---

## 33. tests/integration (deployed workspace, skipped by default)

### conftest.py

Purpose: one SQL connection to the `lh_gold` SQL endpoint of a deployed workspace, used by the other integration tests through the `sql` fixture. (`tests/integration/conftest.py#L1-L5`.)

- Skip unless `SHOPPULSE_IT_WORKSPACE` is set (`#L22-L24`).
- Loads credentials from `SHOPPULSE_SECRETS_FILE` or the environment (`#L35`).
- Gets the workspace and the lakehouse ids (`#L38-L39`).
- Refreshes the SQL endpoints of the four lakehouses (`#L40`), using `generator.e2e.refresh_sql_endpoints` (`#L33`).
- Connects to the `lh_gold` endpoint (`#L41-L44`). Yields a function that runs a query and returns all rows (`#L45`).

Watch out: the connection timeout is 120 seconds (`#L44`) (inferred).

### test_layers.py

Purpose: contract-driven checks Bronze, Silver and Gold through the SQL endpoints. (stated `#L1-L8`.)

- Skip unless the workspace variable is set (`#L29-L30`).
- `PII` set (`#L31`): customer unique id, English comment, review title and message. The test checks none of them is in Gold.
- Contract loading (`#L35-L36`), table names (`#L39-L42`), reference names (`#L45-L47`).
- `TABLES` and `FKS` (`#L50-L51`): all Silver and Gold contract tables except `lh_ml`, with their foreign keys.
- Primary key unique (`#L58-L62`).
- Foreign keys resolve (`#L65-L73`). Gold allows `-1` (unknown member, `#L69`).
- Silver to Gold counts (`#L76-L85`). Gold may have fewer rows only by the quarantined count (`#L85`).
- Bronze to Silver keys (`#L88-L102`). No orphan Silver rows, and any missing key must be in quarantine.
- No PII in Gold (`#L105-L108`).
- Gold freshness (`#L111-L114`). Only when `SHOPPULSE_IT_REPLAY_RUNNING=1`. Limit 20 minutes (`#L32`).
- Stock never negative (`#L117-L120`). Only when `SHOPPULSE_IT_CLEAN=1`, for a fresh environment fed from one replay start (stated `#L15`).

Watch out: the freshness and stock checks are off by default (inferred: they need the right environment). The reconciliation covers four pairs only (`#L76-L77`).

### test_ml_outputs.py

Purpose: checks the `lh_ml` tables: deploy checks always run, data checks skip while a table is empty. (stated `#L1-L16`.)

- Contract tables (`#L29-L32`) and the four expected names (`#L55-L56`).
- Deploy checks: the table exists with exactly the contract columns (`#L61-L67`); `lh_gold` has the shortcut (`#L70-L73`).
- Data checks skip while empty (`#L50-L52`, stated: until the scoring pipeline #96 runs).
- Primary keys and foreign keys (`#L78-L93`).
- Freshness: scored time not in the future, and not more than `ML_LAG_HOURS` behind the Gold load (`#L98-L106`). Default 26 hours (`#L33`, stated: daily scoring plus slack).
- Overwrite tables hold one scoring run (`#L109-L113`).
- Every open order at scoring time has a delay score (`#L118-L129`), with a two-hour allowance for late arrivals (`#L35`, stated).
- Forecast has 28 days per category and warehouse (`#L132-L141`).
- One recommended carrier per region at rank 1 (`#L144-L157`).
- Reorder rows use the current product version (`#L160-L166`).

Watch out: these checks are only as good as the scoring pipeline run before them. `ml-dev.yml` runs them after training.

---

## Guide check: 02-rebuild-guide.md against 6d52c45

Line numbers are the guide's own. "OK" = supported. "Fix" = wrong or missing. "Unverified" = outside this part or no source.

### Fixes

1. **L17 install list. Fix.** Bootstrap and the other scripts call `az` (`infra/bootstrap/bootstrap.ps1#L35-L36`, `#L76`, `#L95`), so Azure CLI and `az login` are needed. `fab.cmd` runs `fabric_cli.main` from the venv (`infra/bin/fab.cmd#L4`), but neither requirements file installs it (`infra/ci/requirements.txt#L1-L6`, `generator/requirements.txt#L1-L9`).
   - Corrected: "Install Azure CLI and run `az login` as the tenant admin. Install the Fabric CLI into `.venv` (confirm the package name on PyPI before you run it)."

2. **L31-L32 tenant and subscription rows. Fix.** The tenant id is in five files: `generator/capacity.py#L27`, `generator/onelake.py#L40`, `generator/schedule.py#L62`, `infra/bootstrap/grant_read.py#L18`, `infra/bootstrap/keyvault.py#L31` (the first row is right). The subscription id is in `generator/capacity.py#L16` and `infra/bootstrap/keyvault.py#L33-L34` (which also sets the resource group `fabric_rg`), so the subscription row is missing `keyvault.py`.
   - Corrected: add `infra/bootstrap/keyvault.py` (subscription and `fabric_rg`) to the subscription row. Add: "`.github/workflows/*` use workspace display names (`deploy.yml#L37-L100`). A renamed workspace needs an edit there."

3. **L42-L44 the `git grep` command. Fix.** Its path list is `fabric generator infra` and misses `tests`. Three hits are outside it: `tests/ci/test_deploy_ai.py#L15`, `tests/pipelines/test_generator.py#L289` and `tests/pipelines/test_scoring_pipeline.py#L119`.
   - Corrected command: `git grep -n -E "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}" -- fabric generator infra tests`
   - Add: "Do not change `generator/replay.py#L27` (it is the uuid5 namespace, not a tenant id, and changing it changes every event id). Do not change the role ids in `infra/bootstrap/keyvault.py#L38-L39` (built-in Azure roles)."

4. **L51 and L67 (step 3 and 4 order). Fix.** The group `sg-shoppulse-sp` is created by `bootstrap.ps1` (`#L126-L133`), so the tenant setting cannot name it before step 4 runs.
   - Corrected: run bootstrap first, then enable "Service principals can use Fabric APIs" for the group (needed before `bootstrap.ps1 -VerifyOnly`, `#L101-L124`).

5. **L65 "covers the data and BI workspaces". Fix.** It creates 11 workspaces: the five feature workspaces (`feat-mgr`, `feat-de1`, `feat-de2`, `feat-bi`, `feat-ds`) plus the six data and BI ones (`infra/bootstrap/bootstrap.ps1#L46-L61`).
   - Corrected: "It creates the 11 workspaces on the capacity: five feature workspaces, and data and BI for dev, test and prod. The AI workspaces and `sp-agent-ai` are created by hand."

6. **L67 GitHub environments. Fix.** `deploy.yml` also uses a `test` environment (`.github/workflows/deploy.yml#L49`). The `prod` secrets are written into the environment by bootstrap (`infra/bootstrap/bootstrap.ps1#L199-L202`), so the environment should exist before bootstrap runs (inferred: `gh secret set --env` needs it).
   - Corrected: "Create GitHub environments `test` and `prod` (you as required reviewer on `prod`) before running bootstrap."

7. **L70-L76 Key Vault step. Fix.** The script needs the resource group `fabric_rg` (`infra/bootstrap/keyvault.py#L34`, `#L102`, `#L107`). It asks for a Nebius key and a model name (`#L134-L140`). A blank answer exits before the readers are granted (`#L137`, `#L140`, `#L147-L150`), so there is no skip.
   - Corrected: "Create resource group `fabric_rg` first. Enter the Nebius key and the model name when asked. If you leave either blank, the script stops before it grants the salt readers, so run it again with a key."

8. **L78-L82 first deploy. Fix.** The deploy workflow's dev job runs only on `dev` (`.github/workflows/deploy.yml#L25`). A manual run from `main` runs the test and prod jobs (`#L47`, `#L76`).
   - Corrected: "Merge to `dev`, or run the `deploy` workflow manually on the `dev` branch."

9. **L84-L94 step 7 (grant_read). Fix.** `grant_read.py` needs `sp-agent-ai` to exist (`infra/bootstrap/grant_read.py#L28`, `#L47-L51`), but step 4 says it is created by hand, and the guide does not order it before step 7.
   - Corrected: "Create `sp-agent-ai` by hand before running `grant_read.py`."

10. **L94 "lh_ml: add agents to the OneLake role DefaultReader". Unsupported.** `grant_read.py` covers only Dev and Test bronze, silver and gold (`infra/bootstrap/grant_read.py#L24-L32`). `DefaultReader` appears only as a role that is kept (`infra/bootstrap/README.md#L48`, `grant_read.py#L5`). Nothing in this part adds it to `lh_ml`.
    - Corrected: "`lh_ml` is not in `grant_read.py`. Give the agents read access to `lh_ml` by hand (the repo does not say how). Or add `lh_ml` to `MATRIX` and run `grant_read.py` again."

11. **L99 relocate for the full set. Fix.** The full set is written to `sample_1` (`generator/relocate.py#L203`, `:g` formatting). The uploader and the replayer default to `sample_0.05` (`generator/onelake.py#L69`, `generator/replay.py#L187`).
    - Corrected: "For Test and Prod, add `--dir generator\data\out\sample_1` to the `onelake` and `replay` commands."

12. **L100 "Upload reference files (`generator.onelake`)". Fix (no command given).**
    - Corrected: `.\.venv\Scripts\python.exe -m generator.onelake --agent dev --what ref`. `--what` takes only `ref` (`generator/onelake.py#L68`). `--agent dev` signs in as the owner (`#L33-L42`) and uploads to `shoppulse-data-dev` (`#L26`, `#L75`). The files go to `lh_bronze.Lakehouse/Files/landing/ref` (`#L58`). Then run `nb_ingest_ref`: `.\.venv\Scripts\python.exe infra\ci\run_notebooks.py --workspace shoppulse-data-dev --names nb_ingest_ref` (`infra/ci/run_notebooks.py#L31-L32`).

13. **L101 `replay sql-load --agent dev`. Valid, with caveats.** `dev` is an allowed agent (`generator/onelake.py#L25`, `generator/replay.py#L184`). The database is found by workspace and name (`replay.py#L156-L169`), and the owner signs in (`onelake.py#L33-L42`). The default `--dir` is `sample_0.05` (`replay.py#L187`). It needs the ODBC 18 driver (`generator/sqlsink.py#L111`).
    - Corrected: keep the command, add `--dir` for other sets, and add: "This writes the shop rows to the Dev database with your own sign-in."

14. **L102 `replay events`. Fix (missing `--agent`).** `--agent` is required (`generator/replay.py#L188-L189`).
    - Corrected: `.\.venv\Scripts\python.exe -m generator.replay events --agent dev --from <date> --to <date>`. Events go to the Dev `es-wms` and `es-carrier` (`generator/eventsink.py#L19`, `#L38-L47`). This path sends no stock receipts (`generator/replay.py#L255`, `live.py#L127-L129`).

15. **L103 "Run nb_silver_microbatch". Fix (no command).**
    - Corrected: `.\.venv\Scripts\python.exe -m generator.schedule run --workspace shoppulse-data-dev` (default notebook `nb_silver_microbatch`, `generator/schedule.py#L27`, `#L88-L110`), or `.\.venv\Scripts\python.exe infra\ci\run_notebooks.py --workspace shoppulse-data-dev --names nb_silver_microbatch`.

16. **L104 "Check ops.run_log and tests/integration". Fix (missing setup).** The integration tests are skipped unless `SHOPPULSE_IT_WORKSPACE` is set (`tests/integration/test_layers.py#L29-L30`, `conftest.py#L22-L24`). The secrets file comes from `SHOPPULSE_SECRETS_FILE` or the environment (`conftest.py#L35`).
    - Corrected: `$env:SHOPPULSE_IT_WORKSPACE = "shoppulse-data-dev"; $env:SHOPPULSE_SECRETS_FILE = "infra\secrets\sp-agent-mgr.env"; .\.venv\Scripts\python.exe -m pytest tests\integration -q` (as in `test_layers.py#L12-L16`). `ops.run_log` is not in this part.

17. **L106 date advice. Fix.**
    - The newest purchase lands between 0 and 6 days before the target, not on it (`generator/relocate.py#L69-L71`). The default target is yesterday in UTC (`#L84`, `#L195`).
    - The shift is computed from the sampled orders (`#L85-L88`), so the 0.05 sample and the full set can have different shifts (inferred).
    - The manifest has row counts only, no dates (`#L185-L189`).
    - `--to` is exclusive (`generator/replay.py#L126`).
    - The example dates in `generator/README.md` (`#L42`, `#L72`, `#L105`) come from an earlier run and do not apply to a new one (inferred).
    - Corrected: "Pick dates from the parquet, not the manifest. For example, read min and max of `purchase_ts` in `sales_order_header.parquet` for the set you load. Use `--to` as an exclusive end. Pass `--target-date` if you want the same output on another day."

18. **L109-L111 ML experiments and models. Fix.** `KEEP_ITEMS` lists the experiments `shoppulse-delivery-delay`, `shoppulse-demand-forecast-v2`, `shoppulse-reorder` and the old `shoppulse-demand-forecast` (`infra/ci/deploy.py#L40-L43`). At this snapshot `nb_ml_demand_train` still uses the old name (`fabric/data/nb_ml_demand_train.Notebook/notebook-content.py#L32`, `#L54`). The guide's "the old demand name may work" is a guess.
    - Corrected: "Create `shoppulse-demand-forecast` (the name `nb_ml_demand_train` uses now). Also create `shoppulse-demand-forecast-v2` for the planned rename (`deploy.py#L41-L43`). Create the models `delivery_delay_purchase`, `delivery_delay_shipped` and `demand_forecast` by hand (`deploy.py#L44`)."
    - Also: the `ml-dev` run must be on `dev` (`.github/workflows/ml-dev.yml#L28`).

19. **Problems table L151 `PERMISSION_DENIED`. Partly supported.** The code says ML items cannot be created by a service principal (`infra/ci/deploy.py#L38-L39`, stated). The error text does not appear in this part (unverified).

20. **Problems table L153 SQL analytics endpoint. Partly supported (inferred).** The replayer uses the SQL database server (`generator/replay.py#L156-L169`). The e2e check uses the lakehouse SQL endpoint (`generator/e2e.py#L104-L105`).

21. **Problems table L156 "Variable library errors in one workspace. Delete it, deploy again." Unsupported.** A search of the snapshot for "delete it, deploy again" and variable library error text finds no source. `docs/cicd.md#L79-L83` describes the value sets, not a fix.
    - Corrected: remove the row, or replace it with "Check the active value set of `vl_shoppulse` (see `docs/cicd.md#L79-L83`). Repair procedure unverified."

### OK (checked)

- L24 venv install command: both requirements files exist (`infra/ci/requirements.txt`, `generator/requirements.txt`).
- L29-L31 tenant row: correct list of five files (see fix 2).
- L33 capacity name and repo: `infra/bootstrap/bootstrap.ps1#L25-L26`, CODEOWNERS (`.github/CODEOWNERS#L2`).
- L36-L39 Dev ids in fabric/bi, fabric/data and fabric/ai: outside this part (not checked).
- L63-L65 bootstrap creates identities and secrets: `infra/bootstrap/bootstrap.ps1#L1-L16`.
- L73, L87, L91: the `keyvault.py` and `grant_read.py` `--dry-run` forms: `grant_read.py#L37`. `keyvault.py` has no dry run (inferred: the guide's line 73 is fine, the dry run in L87 is valid).
- L98 Kaggle download: `generator/download.py#L15-L51`.
- L126 `export_fixtures.py` path: the file exists (`fabric/bi/app/tools/export_fixtures.py`). Its arguments are outside this part.
- L134 `shoppulse-feat-ai`, `shoppulse-ai-prod`: `infra/ci/deploy.py#L62-L65`.
- L140 PR dev to main and approval of prod: `.github/workflows/deploy.yml#L76-L80`.
- L142 schedules off and capacity pause: `generator/schedule.py#L116-L122`, `generator/capacity.py#L52-L53`.
- Problems: L148 capacity paused (`infra/ci/deploy.py#L239`), L149 refresh before DDL (`deploy.py#L17-L21`, `deploy.yml#L43-L44`), L150 report empty (`deploy.py#L17-L18`), L152 ML items vanish (`deploy.py#L38-L45`), L154 agent cannot read files (`infra/bootstrap/README.md#L46-L48`), L155 fab.exe (`infra/bin/fab.cmd#L2-L3`).

### Not checked (outside this part)

L36-L39 Dev ids in `fabric/`; L115-L122 reports, write-back and Activator; L127-L129 app and `npx` commands; L133-L136 AI notebooks and data agent; `docs/` references in general.

---

## Coverage and suspected bugs (summary)

Every file in scope was read at `6d52c45`, including every function and block. The main suspected bugs are:

- Key Vault: a blank Nebius answer stops the script before the salt readers are granted (`infra/bootstrap/keyvault.py#L134-L150`).
- The rebuild guide's `lh_ml` access step has no code behind it (see the guide check).
- `run_notebooks.py` returns 0 when a pattern matches nothing (`infra/ci/run_notebooks.py#L62-L64`).
- `ml-dev` says row counts must not change but never checks them (`.github/workflows/ml-dev.yml#L62-L63`).
- `events` sends no stock receipts (`generator/replay.py#L255`).
- Dead stub `EventstreamSink` (`generator/replay.py#L114-L119`).
- The README's 4-minute retry claim holds only for `sql-load` (`generator/sqlsink.py#L98`, `generator/replay.py#L227`).
- No pagination in the Python workspace lookups (`infra/ci/deploy.py#L162`, `infra/ci/run_notebooks.py#L47`).
- Hard-coded Dev workspace id in `tests/ci/test_deploy_ai.py#L15`.
- Tracked CSV fixture under `.gitignore`'s `*.csv` rule (`.gitignore#L11`).

Untested in this part: the bootstrap and the sign-in scripts (they need Azure), `replay run` with `--inject`, the `run_notebooks` timeout path, and the Eventstream retry path.
