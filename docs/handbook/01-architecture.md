# ShopPulse architecture, low level

Written 2026-12-14 from the code on `dev`. "Proven" means a run or a test showed it. Check the release state before quoting what is in Prod.

## 1. What and why

A fulfilment and supply chain platform on Microsoft Fabric for a fictional German online retailer: a shop, three warehouses (HAM Hamburg, DOR Dortmund, MUC Munich) and carriers.

It answers three questions for an operations manager:

| Question | Name | Delivered by |
|---|---|---|
| What is happening? | Descriptive | Gold, Power BI, Real-Time Dashboard |
| What will probably happen? | Predictive | Late-delivery risk, demand forecast |
| What should I do? | Prescriptive | Reorder and carrier recommendations, write-back |

**Data honesty.** Orders are real Olist (Brazil, Kaggle) records moved to Germany. German geography is synthetic. Warehouse and carrier events are simulated from real order timestamps.

## 2. The whole flow

```
generator/ (laptop)
  ├─ shop rows ──► sqldb_shop (Fabric SQL database) ──mirroring──► lh_bronze.shop_* (shortcuts)
  ├─ WMS events ─► es-wms ─────┬─► lh_bronze.landing_wms_event ──► nb_ingest_events ─► bronze.wms_event
  ├─ carrier ev ─► es-carrier ─┤   (same pattern for carrier)
  │                            └─► kqldb_shoppulse (hot path, 3 days) ─► Real-Time Dashboard
  └─ reference files ─► lh_bronze Files/landing/ref ──► nb_ingest_ref ─► bronze.ref_*

lh_bronze ─► nb_silver_* ─► lh_silver ─► nb_gold_load_* ─► lh_gold (star schema)
lh_gold ─► nb_ml_* ─► lh_ml ──shortcuts──► lh_gold.pred_* / rec_*
lh_gold ─► sm_shoppulse (Direct Lake) ─► rpt_shoppulse, new app-look report
lh_gold ─► exported snapshot ─► Fabric App ──► udf_writeback ──► sqldb_shop wb.* ──► bronze ─► gold.wb_*
lh_gold ─► AI workspaces: data agent, AI functions, search, explained alerts
```

## 3. Workspaces and identities

| Workspace | Purpose | Who writes |
|---|---|---|
| `shoppulse-feat-{mgr,de1,de2,bi,ds}` | Each agent builds and tests alone | That agent |
| `shoppulse-data-dev`, `shoppulse-bi-dev` | Integration | CI `sp-ci-dev` on merge to `dev` |
| `shoppulse-data-test`, `shoppulse-bi-test` | Release check | CI `sp-ci-test` on merge to `main` |
| `shoppulse-data-prod`, `shoppulse-bi-prod` | Production | CI `sp-ci-prod`, after your approval |
| `shoppulse-feat-ai`, `shoppulse-ai-prod` | In-house AI, on paid F2 | AI agent; `sp-ci-prod` |

**Why data and BI are split:** report people get access to the model and report without access to raw data.

**Why one identity per agent:** least privilege, and you can see who did what. A service principal (`sp-*`) is a non-human login.

## 4. Source layer

### `sqldb_shop` (Fabric SQL database)
- **What:** the shop's transaction database. Schema `shop` (orders, items, payments, reviews, customers, products, vendors) and schema `wb` (three write-back tables).
- **Why SQL database:** an online shop writes single rows with keys and constraints. A lakehouse is not built for that.
- **How:** tables from `sql/01_shop_oltp.sql` and `02_writeback_temporal.sql`, procedures from `03_writeback_procs.sql`. `nb_ddl_10_sqldb` (generated from these files) creates them.
- **Temporal tables (`wb`):** SQL keeps every old version of a row. `FOR SYSTEM_TIME ALL` shows history.

### Mirroring
- **What:** Fabric copies every change in the SQL database to OneLake as Delta, automatically (change data capture).
- **Why:** no pipeline to write or schedule; no load on the shop.
- **Where:** `lh_bronze.shop_*` and `wb_*` are shortcuts to the mirrored tables.
- **Measured:** about 25 seconds in a feature workspace.

### `es-wms`, `es-carrier` (Eventstreams)
- **What:** receive JSON events through a custom endpoint (`ReplayerEndpoint`).
- **Two destinations:** `BronzeLanding` (lakehouse, flush every 2 minutes) and `EventhouseHot` (KQL, about 30 seconds).
- **Why two:** hot path for "right now", cold path for history and modelling.
- **Why a landing table:** the Lakehouse destination writes its own types (dates as text, ints as long). `nb_ingest_events` types them to the contract.

### `generator/` (runs on the laptop)
| File | Does |
|---|---|
| `download.py` | Gets Olist from Kaggle |
| `relocate.py`, `geography.py`, `holidays.py`, `categories_de.py` | Germanises: cities, PLZ, EUR, VAT, holidays, names |
| `replay.py`, `live.py` | Replays orders as a live stream |
| `sqlsink.py` | Writes shop rows with idempotent MERGE |
| `eventsink.py` | Sends events to Eventstream |
| `stock.py`, `inject.py` | Stock movements; test anomalies |
| `onelake.py` | Sign-in per target, file upload |
| `schedule.py` | Switches the 15-minute micro-batch on or off |
| `capacity.py`, `e2e.py` | Capacity resume/pause; end-to-end check |

## 5. Contracts and DDL

- **What:** one YAML file per table in `contracts/{bronze,silver,gold,ops}`: columns, types, keys, rules, load style.
- **Why:** the loader and the consumer agree before code is written. Tests fail when they drift.
- **How:** `contracts/_tools/render_ddl.py` turns contracts into `nb_ddl_20_bronze`, `30_silver`, `40_gold`. Never edit those by hand.
- **When:** after every deploy, idempotent. Tables are not stored in git; this code recreates them.

## 6. Bronze → Silver → Gold

| Layer | Rule | Why |
|---|---|---|
| Bronze | As it arrived | Re-process without asking the source again |
| Silver | Typed, deduplicated, pseudonymised, checked | One clean version of the truth |
| Gold | Star schema | Fast and simple for reporting |

### Ingest
| Notebook | Input → output | Key logic |
|---|---|---|
| `nb_ingest_ref` | files → `bronze.ref_*` | Full refresh; bad rows quarantined |
| `nb_ingest_events` | `landing_*` → `bronze.wms_event`, `carrier_event` | Watermark minus 10 minutes; MERGE on `event_id`, so replays add nothing |

### Silver
| Notebook | Builds | Key logic |
|---|---|---|
| `nb_silver_lib` | shared helpers | `conform` (cast, split good/bad), `sync` (MERGE that writes only changes and deletes), `load_table` (quarantine + run log) |
| `nb_silver_ref` | geography, holiday | Run first: others check postcodes against it |
| `nb_silver_master` | customer, product, seller | Customer id replaced by salted hash (`customer_pseudo_id`); salt from Key Vault |
| `nb_silver_orders` | sales_order, order_line, payment | Full compare, not watermark: `changed_at` is business time, a watermark would skip rows |
| `nb_silver_events` | wms_movement, shipment_event | Insert only; events for unknown orders wait up to 24 h |
| `nb_silver_review` | review | Nebius LLM: translation, sentiment, topic; cached by text hash so a text is paid once |
| `nb_silver_selftest` | nothing real | Spark tests of the library |

### Gold
| Notebook | Builds | Key logic |
|---|---|---|
| `nb_gold_load_dims` | dim_geography, seller, warehouse, carrier, customer, product | SCD1 overwrites; SCD2 (customer, product) keeps history versions; surrogate key = `xxhash64`; missing = -1 |
| `nb_ddl_40_gold` | dim_date, dim_time | Static |
| `nb_gold_load_facts` | fact_order_line, payment, delivery, return, stock_snapshot, review | Recompute then MERGE only changes; SCD2 key = version valid at purchase time |
| `nb_gold_load_wb` | wb_* | Current write-back rows without `changed_by` |

`fact_delivery` is an **accumulating snapshot**: one row per order that fills in as pick, pack, ship and deliver happen.

### `nb_silver_microbatch` (orchestrator)
- **What:** ingest, then Silver, then Gold, in one Spark session.
- **Why one session:** small capacity; one notebook activity per step would start a session each.
- **Change detection:** skips Silver and Gold if no Bronze table's Delta version changed.
- **When:** every 15 minutes, **off by default** (`python -m generator.schedule on --workspace <ws>`).
- **Failure:** first failed step stops the rest.

### How it is tracked
- `ops.run_log` in `lh_silver`: one row per table per run: status, rows in and out, watermark.
- `_quarantine_*` tables: rejected rows with `_reason`.
- Delta history on every table (`VERSION AS OF`).

## 7. Real-time path

- `eh_shoppulse` / `kqldb_shoppulse`: `wms_event`, `carrier_event`; 3 days kept, 1 day hot.
- `fn_orders_anomalies`: orders per minute per warehouse, spikes and drops with `series_decompose_anomalies`.
- `rtd_shoppulse`: Real-Time Dashboard, generated by `fabric/bi/tools/gen_rtd.py`.
- **Not proven:** drop detection against a real baseline (#125).

## 8. Data science (`lh_ml`)

| Order | Notebook | Output | Method |
|---|---|---|---|
| 1 | `nb_ml_delivery_features` | features | Only facts known at that moment (no leakage) |
| 2 | `nb_ml_delivery_train` (not daily) | 2 models | LightGBM, time-split backtest |
| 3 | `nb_ml_delivery_score` | `pred_delivery_delay` | MERGE open orders |
| 4 | `nb_ml_demand_features` | features | 28-day horizon |
| 5 | `nb_ml_demand_train` (not daily) | model | Compared with simple baselines |
| 6 | `nb_ml_demand_score` | `pred_demand_forecast` | Write-back override replaces the model |
| 7 | `nb_ml_reorder_run` | `rec_reorder` | Simulates stock policies on held-out days |
| 8 | `nb_ml_carrier_rank` | `rec_carrier` | Shrunk late share per state and carrier |

- **Run by:** `pl_ml_scoring` → `nb_gold_load_scoring` (retries only transient errors). Schedule off.
- **Tracked:** MLflow experiments and models (made by hand: a service principal cannot create them), `ops.run_log`, `docs/model-cards`.
- **Honest results:** shipped-stage AUC 0.815; purchase-stage 0.699 (target 0.75 missed); demand weekly MAPE about 64% (target 20% missed, flat average wins); reorder about 10% fewer units short; carrier differences mostly chance.

## 9. Semantic model and reports

- **`sm_shoppulse`:** Direct Lake on Gold, about 88 measures, relationships from facts to dimensions.
- **Direct Lake:** reads Delta files directly; no import copy. It needs a refresh ("framing") after deploy.
- **Row-level security:** one role per Bundesland (`Region BY` sees only Bavaria) plus `All regions`.
- **Reports:** `rpt_shoppulse` (original) and the app-look version, same model.
- **Deploy binding:** `fabric/bi/parameter.yml` swaps Dev Gold ids for the target environment's.

## 10. Fabric App and write-back

- **App** (`fabric/bi/app`, Rayfin, React): live floor, risk orders, forecast and reorder, typed questions.
- **Data:** `fixtures.json`, a snapshot of Dev Gold made by `tools/export_fixtures.py`. **A new order does not appear** until exported and redeployed.
- **Typed questions:** keyword matching in the browser. No AI.
- **Outside CI:** deployed with `npx rayfin up` under your sign-in.
- **`udf_writeback`** (User Data Function): `delivery_flag`, `forecast_override`, `reorder_policy`. Each runs one stored procedure and records the signed-in user.
- **Why procedures:** the role `wb_writer` may only EXECUTE. **Not proven** as a restricted user.
- **State:** `delivery_flag` proven from the Fabric portal in Dev. Saving from the hosted app is not proven.

## 11. In-house AI

| Item | Does |
|---|---|
| `da_shoppulse` | Data agent: plain-language questions over Gold (10/12 first run, 12/12 after two fixes, small sample) |
| `nb_ai_review_enrich`, `_explicit` | Fabric AI functions; agreement with Nebius 94.6% sentiment, 81.1% topic on 37 reviews |
| `nb_ai_review_embed` | Embeddings and cosine search |
| `nb_ai_explain_anomaly` | One explained alert per anomaly, with a storm guard |

- AI functions need a user sign-in and paid F2.
- Prod AI reads Gold only; review notebooks refuse to run in Prod.

## 12. CI/CD

| Trigger | Runs |
|---|---|
| PR | `checks` (lint, contracts, unit tests), `path-guard` (agent may change only its paths) |
| Merge to `dev` | Deploy Dev |
| Merge to `main` | Deploy Test, integration tests, then wait for your approval, deploy Prod |
| Manual | `ml-dev` (load, train, score in Dev) |

Deploy order: publish without refresh → `nb_ddl_*` → smoke test → refresh model → tests. Refreshing first broke release #149, because the model needed tables the DDL had not made yet.

**Variable library `vl_shoppulse`:** per-environment settings (sample share, Key Vault, salt name).

## 13. One order, end to end

| Step | Where | Check |
|---|---|---|
| 1. Order written | `shop.sales_order_header` | SQL query |
| 2. Mirrored | `lh_bronze.shop_sales_order_header` | same id |
| 3. Cleaned | `lh_silver.sales_order`, `order_line` | EUR, VAT, pseudonym |
| 4. Modelled | `lh_gold.fact_order_line`, `fact_delivery` | keys, not -1 |
| 5. Events arrive | `wms_movement`, `shipment_event` | `fact_delivery` dates fill in |
| 6. Scored | `lh_gold.pred_delivery_delay` | after `pl_ml_scoring` |
| 7. Reported | Power BI | after micro-batch |
| 8. Manager flags | `wb.delivery_flag` → `gold.wb_delivery_flag` | `changed_by` only in SQL |

This chain is **not yet proven in one timed run**.

## 14. Who built what

Six Claude agents (Manager, two data engineers, BI, data scientist, AI engineer), each with a role file in `.claude/agents`, its own paths and identity. You set scope, merge and approve Prod. Work is tracked in GitHub issues, milestones, PRs and `docs/releases`.

## 15. Interview questions

| Question | Short answer |
|---|---|
| Why medallion? | Keep raw, clean once, model for use; re-run any layer |
| Why MERGE, not append? | Idempotent: a re-run changes nothing |
| How do you handle late events? | Watermark with overlap, dedup on id, deferral up to 24 h |
| SCD2 where and why? | Customer and product; a fact keeps the version valid when bought |
| Direct Lake vs Import? | No data copy; reads Delta; needs framing |
| How is personal data handled? | Salted pseudonym in Silver, none in Gold, RLS by state |
| How do you stop a bad release? | Contract tests, path guard, Test integration gate, manual Prod approval |
| What failed and what did you learn? | Refresh before DDL; deploy clean-up deleted hand-made ML items; too little data for the forecast |
| What would you change? | Live data in the app, more history, schedule monitoring, restricted-user test of write-back |

## 16. Not built or not proven

Live data in the app; save from the hosted app; restricted-user write test; drop detection (#125); ops monitoring page (#77); late events after a capacity pause in ingest (#47); n8n auto-start (#5); ML training in Test and Prod.
