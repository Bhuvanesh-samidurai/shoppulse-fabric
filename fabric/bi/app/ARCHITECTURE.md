# How ShopPulse is connected

Read from the repo on 2026-12-13. It describes what the code is built to do; it is not a fresh run of the platform.

## The whole picture

```mermaid
flowchart LR
  G[generator / replayer] -->|orders, stock| SQL[(sqldb_shop)]
  G -->|WMS events| E1[es-wms]
  G -->|carrier events| E2[es-carrier]
  SQL -->|automatic mirror + shortcuts| B[lh_bronze]
  E1 --> B
  E2 --> B
  E1 --> KQL[eh_shoppulse / KQL]
  E2 --> KQL
  B --> S[lh_silver]
  S --> Au[lh_gold]
  Au --> ML[nb_ml_*]
  B -->|forecast overrides| ML
  ML --> LML[lh_ml]
  LML -->|shortcuts| Au
  Au --> SM[sm_shoppulse Direct Lake]
  SM --> R[rpt_shoppulse]
  KQL --> RT[rtd_shoppulse]
  Au -->|export script, snapshot| APP[Fabric App]
  APP -->|signed-in user, not proven yet| UDF[udf_writeback]
  UDF -->|stored procedures| SQL
```

## Step by step

| # | Artifact | Reads | Writes | Started by |
|---|---|---|---|---|
| 1 | `sqldb_shop` (SQL database) | app users, generator | `shop.*` tables, `wb.*` temporal tables | the writers |
| 2 | Mirroring | `sqldb_shop` | OneLake copy; `lh_bronze` shortcuts `shop_*`, `wb_*` | automatic |
| 3 | `es-wms`, `es-carrier` (Eventstreams) | replayer endpoint | `lh_bronze` (`wms_event`, `carrier_event`) and the Eventhouse | events arriving |
| 4 | `nb_ingest_events`, `nb_ingest_ref` | landed events, reference files | Bronze tables, bad rows to quarantine | micro-batch / load |
| 5 | `nb_silver_ref`, `_master`, `_orders`, `_events`, `_review` | Bronze | cleaned, de-duplicated Silver; reviews enriched by an LLM | `nb_silver_microbatch` |
| 6 | `nb_gold_load_dims`, `_facts`, `_wb` | Silver, Bronze `wb_*` | star schema and `gold.wb_*` | `nb_silver_microbatch` |
| 7 | `pl_ml_scoring` runs `nb_gold_load_scoring`, which runs six `nb_ml_*` notebooks (features, scores, reorder, carrier rank) | Gold, forecast overrides | `lh_ml`: `pred_*`, `rec_*` | daily schedule, off by default; training notebooks are run by hand |
| 8 | `sm_shoppulse` (semantic model) | `lh_gold` directly (Direct Lake) | nothing; holds measures and RLS | refresh after deploy |
| 9 | `rpt_shoppulse` (report) | semantic model | | user opens it |
| 10 | `rtd_shoppulse` (Real-Time Dashboard) | Eventhouse | | user opens it |
| 11 | Fabric App | `fixtures.json`, a snapshot exported from Dev Gold | write-back only | user opens it |

`nb_silver_microbatch` runs steps 4 to 6 in order in one Spark session, and skips Silver and Gold when no Bronze
table changed. Its schedule is off unless switched on. `nb_ddl_*` notebooks create the tables once per environment.

## Follow one order

1. The generator writes it to `sqldb_shop`.
2. The mirror makes it visible in `lh_bronze` through a shortcut.
3. Warehouse and carrier events for it arrive through the Eventstreams.
4. Silver joins and cleans; Gold turns it into `fact_order_line`, `fact_payment` and `fact_delivery`
   (one row that fills in as the order is picked, packed, shipped and delivered).
5. The ML notebooks may score its chance of being late into `pred_delivery_delay`.
6. The report reads it through the semantic model. The app shows it after the next export.

## Follow one delay flag

1. You click **Flag delay** in the app and sign in.
2. The browser calls `udf_writeback` with your token. (Coded, not yet run.)
3. The function calls a stored procedure; `sqldb_shop` keeps the current row and its history, with who changed it.
4. The mirror carries it to `lh_bronze`; `nb_gold_load_wb` loads `gold.wb_delivery_flag`, without the user name.
5. The semantic model can read it from there. The app's own figures do not change: they are a snapshot.

## Follow one forecast override

1. You set units for a week in **Products & Inventory**.
2. It takes the same path as a flag: `udf_writeback` → `sqldb_shop` → mirror → `lh_bronze.wb_forecast_override`.
3. At the next scoring run `nb_ml_demand_score` reads that table. Your number replaces the model's for those days.
4. `nb_ml_reorder_run` then works out reorder suggestions from the new forecast.

That is the loop: a manager's decision changes what the system recommends next.

## Around the data

- **Environments:** `vl_shoppulse` holds per-environment values; `infra/ci/deploy.py` publishes Dev, Test, Prod
  from git (see `docs/cicd.md`).
- **AI workspace:** the data agent `da_shoppulse` and the AI notebooks live separately and only read Gold
  (`docs/ai/architecture.md`). The app's chat panel is **not** that agent: it has six ready-made questions.
- **More detail:** `docs/data-model.md` (tables and keys), `docs/report-guide.md` (report and app).
