# CI/CD (owner: DE Manager)

## Flow

| Trigger | Workflow / job | Target | Identity |
|---|---|---|---|
| PR to `dev` or `main` | `ci` / `checks` | Lint, contract YAML, unit tests | — |
| PR to `dev` or `main` | `ci` / `path-guard` | Branch prefix may only change its own paths (`infra/ci/ownership.yml`) | — |
| Push to `dev` (merge) | `deploy` / `dev` | `shoppulse-data-dev`, `shoppulse-bi-dev` | `sp-ci-dev` |
| Push to `main` (release) | `deploy` / `test` | `shoppulse-data-test`, `shoppulse-bi-test`, plus integration tests | `sp-ci-test` |
| After `test` succeeds | `deploy` / `prod` | `shoppulse-data-prod`, `shoppulse-bi-prod`, `shoppulse-ai-prod` | `sp-ci-prod`; **waits for Bhuvanesh's approval** (GitHub Environment `prod`) |
| Agent, by hand | `infra/ci/deploy.py --env feat --agent <x>` | `shoppulse-feat-<x>` (agent `ai`: `fabric/ai` only) | The agent's own service principal |

**`fabric/ai` (#104).** There is no Dev or Test target. It goes to `shoppulse-feat-ai` (by the AI agent) and to `shoppulse-ai-prod` (prod job only). `fabric/ai/parameter.yml` swaps Dev Gold for Prod Gold in prod: `SRC_WS` in the notebooks, and the data agent's `lh_gold` workspace and item IDs. In feat it keeps Dev Gold. Prod never unpublishes in `shoppulse-ai-prod`, because `lh_ai` and the Activator are built there by hand. `deploy.py --dry-run` prints the plan offline: workspace, items and swaps.

**Every deploy runs these steps:**
1. `deploy.py --no-refresh`: fabric-cicd publishes `fabric/data` and `fabric/bi` (and `fabric/ai` in Prod).
2. `run_notebooks.py "nb_ddl_*"`: DE2's idempotent DDL notebooks, one at a time.
3. `run_notebooks.py nb_ops_smoke`: the smoke test.
4. `deploy.py --refresh-only`: Direct Lake refresh of `sm_shoppulse`. It runs after DDL because the model reads tables and shortcuts that DDL creates (`lh_ml`, `pred_*`, `rec_*`). The Test deploy of release #149 failed when the refresh ran first (#150).
5. Test only: `tests/integration` against `shoppulse-data-test`, the gate for Prod.

Feature deploys (`--env feat`) still refresh right after publishing. Run the DDL notebooks first if your model reads new tables.

Deploys only trigger when `fabric/**`, `infra/ci/**` or `deploy.yml` changed. Otherwise use **Run workflow** (`workflow_dispatch`).

**The capacity must be running.** If `fabcapacity1` is paused, the deploy fails with a hint. Resume it and re-run the job.

**ML in Dev (`ml-dev`, manual only).** Actions → `ml-dev` → Run workflow on `dev`. It runs under `sp-ci-dev` in `shoppulse-data-dev` and does these steps:
1. Optional Silver and Gold loads (`load` input, after a Bronze backfill), then `tests/integration/test_layers.py` as evidence.
2. Features and training (`train` input, needed once and after any model change). The training registers new model versions in Dev.
3. `pl_ml_scoring` twice.
4. `tests/integration/test_ml_outputs.py`.

**ML items are pre-created by a user (#134).** A service principal cannot create ML experiments or models: Learn lists Create ML Experiment as user-only, and `mlflow.set_experiment` under `sp-ci-dev` failed with `PERMISSION_DENIED`. Bhuvanesh creates these six items once in each workspace where CI trains. They exist in `shoppulse-data-dev` (checked 2026-12-11); Test and Prod need them before their first training run. After that, CI only logs runs and registers versions:

| Item | Type | Used by |
|---|---|---|
| `shoppulse-delivery-delay` | MLExperiment | `nb_ml_delivery_train` |
| `shoppulse-demand-forecast-v2` | MLExperiment | `nb_ml_demand_train` (renamed from `shoppulse-demand-forecast`, which is stuck in Fabric: #155, #156) |
| `shoppulse-reorder` | MLExperiment | `nb_ml_reorder_run` |
| `delivery_delay_purchase` | MLModel | `nb_ml_delivery_train` (purchase stage) |
| `delivery_delay_shipped` | MLModel | `nb_ml_delivery_train` (shipped stage) |
| `demand_forecast` | MLModel | `nb_ml_demand_train` |

The names must match the notebooks exactly. A renamed experiment or model in the code needs a new item created by hand first.

**The deploy's orphan clean-up keeps these six items (#153).** They aren't in the repo, so `unpublish_all_orphan_items` would delete them; until #153 it did, and Dev lost its three experiments on 2026-12-11. `deploy.py` passes `item_name_exclude_regex=KEEP_REGEX`, built from `KEEP_ITEMS`. fabric-cicd applies it with `re.match`, so the pattern is anchored at both ends and keeps exact names only. **To rename or add an ML item, the order matters:**
1. DE Manager adds the new name to `KEEP_ITEMS` and to the table above. This merges and deploys to Dev first.
2. Bhuvanesh creates the item by hand.
3. The owner changes the notebook.

`tests/ci/test_keep_ml_items.py` fails if a name used by an `nb_ml_*` notebook is not kept, because the next deploy would delete that item. It also fails if a kept name is unused, unless that name is listed in the test's `TRANSITION` with a reason. `TRANSITION` currently holds the old and new demand experiment names; both entries come out after the rename (#155).

It needs Gold loaded in Dev and takes up to about 3 h on F2. `run_notebooks.py --names` runs items in the given order and stops at the first failure. Add `--item-type DataPipeline` to run pipelines.

## For agents: deploy your branch to your feature workspace

```powershell
.\.venv\Scripts\python.exe infra\ci\deploy.py --env feat --agent de1 --secrets-file infra\secrets\sp-agent-de1.env
.\.venv\Scripts\python.exe infra\ci\run_notebooks.py --workspace shoppulse-feat-de1 --pattern "nb_ingest_*" --secrets-file infra\secrets\sp-agent-de1.env
```

**Feature deploys never delete anything.** Dev, Test and Prod deploys unpublish items that were removed from the repo, except the six hand-created ML items above and anything in `shoppulse-ai-prod`. Data items (Lakehouse, SQL DB, Eventhouse, KQL DB, Warehouse) are never deleted automatically, because fabric-cicd leaves them alone unless a feature flag is set.

## Repo layout for Fabric items

```
fabric/data/   -> shoppulse-data-<env>  (lakehouses, notebooks, pipelines, eventstreams, eventhouse, SQL DB, UDFs, variable library)
fabric/bi/     -> shoppulse-bi-<env>    (semantic model, reports, KQL dashboard)
```

Items use Fabric's Git format: `<name>.<Type>/` with a `.platform` file. Naming conventions decide ownership (see `infra/ci/ownership.yml`).
- Notebooks: `nb_ingest_*`, `nb_silver_*`, `nb_gold_load_*` (DE1); `nb_ddl_*` (DE2); `nb_ml_*` and `nb_eda_*` (DS); `nb_ops_*` (Manager).
- Lakehouses: `lh_bronze`, `lh_silver`, `lh_gold`, `lh_ml` (DE2).

## Per-environment settings

- **Variable Library `vl_shoppulse`** (`fabric/data/vl_shoppulse.VariableLibrary/`).
  - Value sets: `dev`, `test`, `prod`. fabric-cicd activates the one matching the environment; feature workspaces use the default values.
  - Variables: `env_name`, `sample_fraction` (0.05 in feature and Dev, 1.0 in Test and Prod), `microbatch_minutes` (15).
  - Secrets (#34): `key_vault_uri` (Key Vault `kv-shoppulse-64c37a`), `salt_secret` (`pseudo-salt-nonprod` in feature and Dev, `pseudo-salt-test`, `pseudo-salt-prod`), `nebius_base_url`. Notebooks read the values with `notebookutils.credentials.getSecret(key_vault_uri, name)` as the identity that runs them.
  - In notebooks: `notebookutils.variableLibrary.get("$(/**/vl_shoppulse/<name>)")`.
- **`parameter.yml`** (`fabric/data/` or `fabric/bi/`): fabric-cicd find/replace for IDs that differ per workspace.
  - Example: a notebook's default lakehouse becomes `$items.Lakehouse.lh_silver.$id`.
  - For BI: the semantic model's Direct Lake source points at the Gold lakehouse in the data workspace of the same environment.
  - Create the file only when the first entry is needed. fabric-cicd rejects an empty or comment-only file.
- **`lh_ml` (#90): no ID swap needed.** fabric-cicd publishes `fabric/data/lh_ml.Lakehouse` with the other lakehouses. Step 2 (`nb_ddl_40_gold`) then creates the four DS output tables in `lh_ml` and the `lh_gold.dbo.pred_*` / `rec_*` shortcuts.
  - The notebook resolves the workspace and lakehouse IDs by name at run time (`currentWorkspaceId` and the items API). The same item works in feature, Dev, Test and Prod.
  - It is idempotent: existing tables are only evolved, and existing shortcuts are skipped.
  - Check: `python -m pytest tests/integration/test_ml_outputs.py` (see below). Data checks skip while the tables are empty, until the scoring pipeline (#96) runs.
- **BI binding (#71):** `fabric/bi/parameter.yml` swaps the semantic model's Direct Lake source.
  - In Git the model points at Gold in `shoppulse-data-dev`, by workspace and lakehouse ID; Direct Lake rejects name-based OneLake paths, as tested. Feature workspaces and Power BI Desktop use that as is.
  - On each Dev/Test/Prod deploy, fabric-cicd replaces the two IDs with the same environment's Gold, looked up by name at deploy time: `$workspace.shoppulse-data-<env>.$id` and `$workspace.shoppulse-data-<env>.$items.Lakehouse.lh_gold.$id`.
  - The deploying CI identity must see `shoppulse-data-<env>`.
  - Verified 2026-12-04: a probe model deployed with environment `test` framed against `shoppulse-data-test/lh_gold`.
## Item support spike (2026-11-22)

**Method:** `sp-agent-mgr` created and deleted each item type in `shoppulse-feat-mgr` through the Fabric REST API. fabric-cicd 1.4.0 lists all of them as deployable.

| Item type | Service principal create/delete | fabric-cicd |
|---|---|---|
| Lakehouse | ✅ | ✅ (never auto-deleted) |
| Notebook | ✅ | ✅ (deployed + run end to end) |
| DataPipeline | ✅ | ✅ |
| Environment | ✅ | ✅ |
| VariableLibrary | ✅ | ✅ (deployed, value set activated) |
| Eventhouse | ✅ | ✅ (never auto-deleted) |
| KQLDatabase | ✅ | ✅ (never auto-deleted) |
| Eventstream | ✅ | ✅ |
| SQLDatabase | ✅ | ✅ (never auto-deleted) |
| UserDataFunction | ✅ | ✅ |
| Reflex (Activator) | ✅ | ✅ |
| MLExperiment | ✅ | ✅ |
| KQLDashboard | ✅ | ✅ |
| SemanticModel, Report | Not spiked. They need a definition and a source. | ✅. Verify when BI commits the first model. |

**Result:** nothing needs a `fab` fallback script so far. Still to re-check when they first appear:
- Eventstream sources and destinations, which carry connection IDs and may need `parameter.yml`.
- Semantic model rebinding.

## Local tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r infra\ci\requirements.txt
.\.venv\Scripts\python.exe -m pytest tests -q
```

## Integration tests

`tests/integration/` runs against a deployed data workspace through the `lh_gold` SQL endpoint. `conftest.py` holds the shared connection.
- `test_layers.py`: Bronze → Silver → Gold keys, FKs, row counts, PII.
- `test_ml_outputs.py` (#90): checks that the `lh_ml` tables and Gold shortcuts exist. It also checks PKs and FKs; that `scored_at` lags Gold by no more than `SHOPPULSE_IT_ML_LAG_HOURS` (default 26); that each overwrite table holds one run; and the grain. Data checks skip while a table is empty.

```powershell
$env:SHOPPULSE_IT_WORKSPACE = "shoppulse-data-dev"
$env:SHOPPULSE_SECRETS_FILE = "infra\secrets\sp-agent-mgr.env"
.\.venv\Scripts\python.exe -m pytest tests\integration -q
```
