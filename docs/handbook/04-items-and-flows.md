# Every item: workspace, connections, trigger, speed

From the repo at `dev` commit `6d52c45`. The live workspaces were **not** opened to compare, so an item made or changed by hand may differ.

## Kinds of flow

| Kind | Meaning here |
|---|---|
| **Continuous** | Moves by itself within seconds or minutes |
| **Scheduled** | Runs on a timer. **Both timers in this project are off unless you switch them on** |
| **On deploy** | Runs when code is merged |
| **On demand** | A person or a click starts it |

## The flow

```mermaid
flowchart LR
  GEN[generator on laptop] -->|on demand| SQL[sqldb_shop]
  GEN -->|on demand| ES[es-wms, es-carrier]
  SQL -->|continuous mirroring| BR[lh_bronze]
  ES -->|continuous| BR
  ES -->|continuous| KQL[kqldb_shoppulse]
  KQL -->|30 s refresh| RTD[rtd_shoppulse]
  BR -->|15 min micro-batch, off by default| SI[lh_silver]
  SI -->|same batch| GO[lh_gold]
  GO -->|daily 03:00 UTC, off by default| ML[lh_ml]
  ML -->|shortcuts| GO
  GO -->|Direct Lake| SM[sm_shoppulse]
  SM --> RPT[reports]
  GO -->|manual export and redeploy| APP[Fabric App]
  APP -->|click| UDF[udf_writeback]
  UDF --> SQL
  GO -->|shortcuts| AI[AI workspaces]
```

## Which workspace holds what

| Workspace | Items | Filled by |
|---|---|---|
| `shoppulse-data-dev`, `-test`, `-prod` | Everything in `fabric/data` (section 1), plus ML experiments and models made by hand | CI deploy |
| `shoppulse-bi-dev`, `-test`, `-prod` | Everything in `fabric/bi` (section 2) | CI deploy |
| `shoppulse-ai-prod` | Everything in `fabric/ai` (section 3), plus `lh_ai` and alert items made by hand | CI deploy after approval |
| `shoppulse-feat-ai` | `fabric/ai`, built on F2 | AI agent |
| `shoppulse-feat-{mgr,de1,de2,bi,ds}` | Each agent's test copies | The agent |
| App host (published to `shoppulse-feat-bi` so far) | Fabric App | `npx rayfin up` by you |

## 1. Data workspace

### Storage and streaming
| Item | Gets data from | Sends to | Trigger |
|---|---|---|---|
| `sqldb_shop` | generator; `udf_writeback` | `lh_bronze` mirror | On demand |
| `es-wms`, `es-carrier` | generator | `lh_bronze` landing tables, `kqldb_shoppulse` | Continuous (lake flush 2 min, KQL about 30 s) |
| `eh_shoppulse` / `kqldb_shoppulse` | the two eventstreams | dashboard, anomaly function | Continuous; keeps 3 days |
| `lh_bronze` | mirror, eventstreams, reference files | Silver notebooks | Mirror continuous |
| `lh_silver` | Silver notebooks | Gold notebooks; holds `ops.run_log` | With micro-batch |
| `lh_gold` | Gold notebooks, `lh_ml` shortcuts | model, ML, app export, AI | With micro-batch |
| `lh_ml` | ML notebooks | Gold shortcuts `pred_*`, `rec_*` | With scoring |
| `vl_shoppulse` | git | notebooks read settings | On deploy |

### Notebooks
| Notebook | Reads → writes | Started by | Kind |
|---|---|---|---|
| `nb_ddl_10_sqldb` | SQL files → `sqldb_shop` tables, procedures | deploy | On deploy |
| `nb_ddl_20_bronze`, `30_silver`, `40_gold` | contracts → empty tables, shortcuts, `dim_date`, `dim_time` | deploy | On deploy |
| `nb_ops_smoke` | settings → check | deploy | On deploy |
| `nb_ingest_ref` | reference files → `bronze.ref_*` | you | On demand |
| `nb_silver_microbatch` | runs the nine notebooks below in order | 15-minute schedule or you | Scheduled, off |
| 1 `nb_ingest_events` | landing → `bronze.wms_event`, `carrier_event` | micro-batch | Scheduled |
| 2 `nb_silver_ref` | `ref_*` → geography, holiday | micro-batch | Scheduled |
| 3 `nb_silver_master` | shop master data → customer, product, seller | micro-batch | Scheduled |
| 4 `nb_silver_orders` | orders, items, payments → Silver | micro-batch | Scheduled |
| 5 `nb_silver_events` | events → movements, shipments | micro-batch | Scheduled |
| 6 `nb_silver_review` | reviews → `silver.review` (Nebius) | micro-batch | Scheduled |
| 7 `nb_gold_load_dims` | Silver → dimensions | micro-batch | Scheduled |
| 8 `nb_gold_load_facts` | Silver + dimensions → facts | micro-batch | Scheduled |
| 9 `nb_gold_load_wb` | `bronze.wb_*` → `gold.wb_*` | micro-batch | Scheduled |
| `nb_silver_lib` | shared functions | included by others | With caller |
| `nb_silver_selftest` | test data only | tests | On demand |

Steps 2 to 9 are skipped when no Bronze table changed.

### Scoring
| Item | Does | Started by | Kind |
|---|---|---|---|
| `pl_ml_scoring` | runs `nb_gold_load_scoring` | daily schedule (03:00 UTC default) or you | Scheduled, off |
| `nb_gold_load_scoring` | delivery features → score → demand features → score → reorder → carrier | pipeline | With pipeline |
| `nb_ml_delivery_train`, `nb_ml_demand_train` | register new models | `ml-dev` workflow or you | On demand |

The six other `nb_ml_*` notebooks are the steps inside `nb_gold_load_scoring`.

### Write-back
| Item | Reads → writes | Kind |
|---|---|---|
| `udf_writeback` | app or portal → procedure → `wb.*` in `sqldb_shop` | On demand, saved at once |

The saved row reaches Bronze by mirroring, but reaches Gold only at the next micro-batch.

## 2. BI workspace

| Item | Gets data from | How fresh |
|---|---|---|
| `sm_shoppulse` | `lh_gold`, Direct Lake | As fresh as Gold. Deploy also refreshes it. Automatic updates are not set in the code; check the model settings |
| `rpt_shoppulse`, `rpt_shoppulse_v2` | `sm_shoppulse` | When you open or refresh |
| `rtd_shoppulse` | `kqldb_shoppulse` | Real time, auto refresh every 30 s |
| Fabric App | `fixtures.json` snapshot | **Not live.** Changes only after export and redeploy |

## 3. AI workspaces

| Item | Reads → writes | Kind |
|---|---|---|
| `da_shoppulse` | Gold → answers | On demand |
| `nb_ai_review_enrich`, `_explicit` | Dev review text → `lh_ai` | On demand, your sign-in, not in Prod |
| `nb_ai_review_embed` | reviews → vectors in `lh_ai` | On demand, not in Prod |
| `nb_ai_explain_anomaly` | one anomaly row → `lh_ai.ai_alert` | Meant to be called by Activator through a pipeline |

The Activator rule and that pipeline are **not in git**, and their current state was not checked.

## 4. So is it real time?

| Path | Answer |
|---|---|
| Events → KQL → dashboard | Yes, about a minute |
| Orders → Bronze | Yes, mirroring (about 25 s measured in a feature workspace) |
| Bronze → Silver → Gold → Power BI | No. 15-minute batch when switched on; one run took about 11 minutes, so plan for up to about 25 minutes (inferred) |
| Predictions | No, daily when switched on |
| Fabric App figures | No, manual snapshot |
| Write-back save | Yes into SQL; reports see it after the next batch |

Right now, with both schedules off, only mirroring, eventstreams and the dashboard move by themselves, and only while data is sent and the capacity runs.
