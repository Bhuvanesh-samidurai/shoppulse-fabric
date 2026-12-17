# Code walkthrough B: machine learning and AI

Part B of the code walkthrough. It covers the machine learning notebooks (`nb_ml_*`), the daily scoring notebook and pipeline, the in-house AI notebooks and data agent (`fabric/ai/`), and their tests. For the overall picture of the project see [../01-architecture.md](../01-architecture.md). For how to rebuild it, see [../02-rebuild-guide.md](../02-rebuild-guide.md).

## How to read this

- **Source.** Every line reference is to commit `6d52c45` (merge of PR #173), read with `git show 6d52c45:<path>`. Format: `path#Lx-Ly`. Line numbers count the notebook file itself, including its `# META` and `# CELL` markers.
- **Labels.** Every reason is tagged **(stated)** when it comes from a code comment, README, `docs/`, or `SPEC.md`. It is tagged **(inferred)** when it is my own reading. Results are quoted only with their source file.
- **Watch out.** Possible bugs, untested paths and doc/code mismatches are listed under "Watch out" in each file, and again in the summary at the end. Items marked "verify" were not run; they are based on reading the code.
- **ML terms.** Explained in a few words where they first appear, and collected in the glossary at the end.

## Map of the part

Data flows left to right. The daily run calls the first six notebooks in this order. The three training notebooks run separately.

```mermaid
flowchart LR
  G[(lh_gold, Gold star schema)] --> DF[nb_ml_delivery_features]
  DF --> DS[nb_ml_delivery_score]
  G --> MF[nb_ml_demand_features]
  MF --> MS[nb_ml_demand_score]
  MS --> RR[nb_ml_reorder_run]
  DS --> CR[nb_ml_carrier_rank]
  DT[nb_ml_delivery_train] -. registers models .-> DS
  MT[nb_ml_demand_train] -. registers model .-> MS
  OR[nb_gold_load_scoring] --> DF
  PL[pl_ml_scoring] --> OR
  AI[fabric/ai: enrich, embed, alert, data agent] -. reads Dev Gold only .-> G
```

Outputs land in `lh_ml` (the ML lakehouse). Gold exposes them through shortcuts, created by `nb_ddl_40_gold` (stated: `fabric/data/nb_ml_delivery_score.Notebook/notebook-content.py#L107`; `fabric/data/nb_ml_demand_score.Notebook/notebook-content.py#L135`). That notebook is outside this part and was not read.

---

## Part 1. Data science notebooks (`fabric/data/nb_ml_*`)

### Shared patterns (apply to every notebook below)

These appear in every notebook, so they are described once here.

- **Gold source fallback.** Feature and reorder notebooks read Gold from their own workspace. If `lh_gold` is empty there, they read from `shoppulse-data-test`, but only in a `shoppulse-feat-*` workspace. Anywhere else they raise. Example: `fabric/data/nb_ml_delivery_features.Notebook/notebook-content.py#L56-L65`.
  - Reason (stated): "never train on another environment's data" (same file, `#L59`); the model cards repeat the rule (`docs/model-cards/delivery-delay.md#L57`; `docs/model-cards/demand-forecast.md#L54`).
- **Failure log.** `get_ipython().set_custom_exc(...)` writes the traceback to `lh_ml/Files/ml_logs/<notebook>.txt`, then shows it. Reason (stated, in the code comment): "Spark driver logs are often unavailable". Example: `fabric/data/nb_ml_demand_train.Notebook/notebook-content.py#L46-L53`.
- **Run ID.** Each run gets an ID with a timestamp and a random suffix (for example `mlfc-...`, `mlscore-...`), written into `_run_id`. Reason (inferred): it lets you find which run wrote each row.
- **Overwrite or MERGE.** Feature and reorder tables are overwritten in full. The delivery score notebook uses MERGE on `delivery_key`. Reason for the MERGE (stated, `fabric/data/nb_ml_delivery_score.Notebook/notebook-content.py#L15-L16`): "Idempotent: the same features and model give the same rows".
- **Idempotency.** Running a notebook twice gives the same rows, except `scored_at`, `_updated_at` and `_run_id`. The integration test checks row counts after two pipeline runs (`tests/integration/test_ml_outputs.py#L9`; `.github/workflows/ml-dev.yml#L62-L63`).

### 1.1 `nb_ml_demand_features`

- **Path.** `fabric/data/nb_ml_demand_features.Notebook/notebook-content.py` (174 lines). Platform file: `fabric/data/nb_ml_demand_features.Notebook/.platform`.
- **Purpose (stated, `#L13-L22`).** Turns Gold order lines into one row per series, origin day and horizon, for a direct multi-horizon model. A **series** is one category in one warehouse. **Horizon** is how many days ahead the forecast is for (1 to 28). **Direct** means one model handles every horizon, with the horizon as a feature, instead of one model per horizon.
- **Inputs.** Gold tables `fact_order_line`, `dim_product`, `dim_warehouse`, `dim_date`.
- **Outputs.** `lh_ml.dbo.ml_demand_features`, full overwrite (`#L164-L165`).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header comment | `#L13-L22` | States the rules: every feature uses days up to the origin; the target day contributes only calendar facts; the newest origin is the scoring set with `y = null`. | (stated) |
| Imports and constants | `#L23-L32` | `HORIZON = 28`; `BULK_FRACTION = 0.25`. | (stated) window rule, see next row |
| Workspace and paths | `#L34-L41` | `onelake()` builds an `abfss://` path from a lakehouse name. `ml_root` points at `lh_ml`. | (inferred) helper |
| Failure log | `#L44-L51` | Shared pattern, see above. | (stated) |
| Gold source | `#L54-L70` | `workspace_id()` looks up a workspace GUID by name through the REST API. Uses the fallback rule above. | (stated) |
| Read Gold | `#L81-L90` | Reads product category, warehouse keys, daily units per category and warehouse (`fact_order_line` grouped by date, category and warehouse), and calendar flags. Unknown category becomes `"unknown"`. | (inferred) |
| Bulk window | `#L92-L97` | Total units per day. Keeps days from the first to the last day with at least 25% of the 90th-percentile daily volume. | (stated, `#L19-L20`): "the first and last days of a replay are partial" |
| Wide matrix | `#L99-L105` | Pivots to one column per series, one row per day, missing days filled with 0. `U` is the matrix. | (inferred) |
| Rolling helpers | `#L108-L117` | `roll()` is a rolling mean with `min_periods=1`. Computes 7, 14 and 28-day means per series, and 28-day means per category and per warehouse. | (inferred) |
| Origins | `#L128-L129` | Origins start at day 7 of the window (index 6), so every origin has a full week of history. | (stated, `#L128`) |
| Horizon loop | `#L131-L156` | For each horizon `h`: target index `t = origin + h`; `y` is the actual units (NaN after the last day). Lags are the same weekday 1 to 4 weeks back, using only weeks that are not after the origin. `k0 = ceil(h/7)` is the first lag that is not after the origin (`#L135`). Builds one block per horizon with calendar flags of the target day. | (stated, `#L16-L17`): only same-weekday past values at least one week before the target |
| Ratios and write | `#L158-L167` | Merges warehouse codes, adds ratio columns (`r7`, `r14`, `rsn`, `rdow`) against `base = m28 + 0.05`, writes the table. The `+0.05` avoids division by zero. | (stated, `#L159`): "Level-free ratios ... the model learns multiplicative corrections only" |

**Watch out.**
- The ratio columns (`base`, `r7`, `r14`, `rsn`, `rdow`) are written but never used. The training notebook's feature list (`nb_ml_demand_train` `#L39-L40`) uses the raw levels `m7`, `m14`, `m28`, `snaive` and `dow_mean4`. So the header comment at `#L159` does not match what the model does (verified by reading both lists). This is a dead-column and doc mismatch, not a leak.
- Series with no sales on some days are filled with 0 (`#L100`). That is correct for demand, but it means "no row" and "zero sales" look the same in the feature table.

**Connects to.** `nb_ml_demand_train` reads the table to train. `nb_ml_demand_score` reads the newest origin to forecast. `nb_ml_reorder_run` does not read the feature table, only the forecast.

### 1.2 `nb_ml_demand_train`

- **Path.** `fabric/data/nb_ml_demand_train.Notebook/notebook-content.py` (206 lines).
- **Purpose (stated, `#L13-L19`).** Trains one global LightGBM model (a gradient-boosted tree model, many small decision trees added together) with Poisson loss. Poisson is a count distribution, so it suits daily unit counts. Runs a rolling-origin backtest (train on the past, test on the next block, move the origin, repeat). Compares against two baselines: seasonal naive (same weekday last week) and flat level (28-day mean).
- **Inputs.** `lh_ml.dbo.ml_demand_features`.
- **Outputs.** MLflow experiment `shoppulse-demand-forecast`; registered model `demand_forecast`; `lh_ml/Files/ml_logs/nb_ml_demand_train_summary.json`; `meta.json` (features, categories, fold results, champion, SHAP values) attached to the run.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L19` | Purpose and the offset rule. | (stated) |
| Imports | `#L20-L29` | LightGBM, MLflow, NumPy, pandas, SciPy's Poisson. | (inferred) |
| Constants | `#L31-L40` | `LONG_HISTORY_DAYS = 150`. `TARGET_MAPE = 0.20`. `MIN_ROWS = 500`. Hyperparameters: 250 trees, 15 leaves, minimum 100 rows per leaf, subsample and column sample 0.8, L2 penalty 5. Features list (`#L39-L40`). | (stated) MAPE target in `docs/model-cards/demand-forecast.md#L9`. Hyperparameters: (inferred), no tuning record found |
| Paths and logs | `#L42-L55` | Same pattern as above. Sets the experiment and turns off LightGBM autolog (automatic logging), so logging is explicit. | (inferred) |
| Load and offsets | `#L66-L73` | Reads features, finds the last day, the first day and the history length (`+6` covers the first origin's lookback). Fold offsets: `[84, 56, 28]` days when history is at least 150 days, else `[28, 21, 14]`. | (stated, `#L15-L19`): short history uses short offsets so each fold tests close to 28 days |
| Data guard | `#L76-L95` | `check_training_data()` raises before fitting if there are fewer than 500 labelled rows, no positive demand, or any fold with an empty train or test set. Its message begins "insufficient training data". | (inferred) that a silent empty fit would look like a good model. Tested in `tests/ml/test_training_guard.py` |
| Metric helpers | `#L98-L125` | `prepare()` sets categories with a fixed category list so unseen values become NaN. `mape()` skips zero-demand rows. `wape()` = sum of absolute error over sum of actuals. `metrics()` gives daily, weekly (7-day buckets per series), and total daily error. | (stated, `#L119`): MAPE "only on buckets with demand" (zero actuals make MAPE infinite) |
| MLflow params | `#L137-L140` | Logs hyperparameters, offsets, horizon and row counts. | (inferred) |
| Backtest folds | `#L141-L156` | For each offset: train on labelled rows whose target day is not after the origin; test on the rows whose origin is that day (so the test covers 28 days of horizons). Scores model, seasonal naive and flat. | (stated, `#L15-L16`) |
| Pooled and mean | `#L157-L163` | Pools all test rows and computes mean across folds. Logs `meets_target_weekly` and `beats_snaive_weekly`. | (stated) |
| Champion | `#L165-L171` | LightGBM is the champion only if it beats the flat level on both weekly MAPE and weekly WAPE. Otherwise the flat level is used. | (stated, `#L165-L166`): "a model that cannot beat a 28-day mean should not ship" |
| Interval check | `#L173-L176` | 80% Poisson interval (10th and 90th percentiles) on the champion. Logs empirical coverage. | (stated) |
| Final fit and SHAP | `#L178-L181` | Refits on all labelled rows. Exact TreeSHAP values (per-row feature contributions) from LightGBM's `pred_contrib`. Keeps the top 10 by mean absolute value. | (stated, `#L180`) "exact TreeSHAP values" |
| Artifacts | `#L182-L189` | Writes `meta.json` to the run. Sets tags with the top three SHAP features and the champion. | (inferred) |
| Register | `#L190-L193` | Logs the model to MLflow and registers it as `demand_forecast`. Takes the highest version number as the new version. | (inferred) |
| Summary file and print | `#L195-L199` | Writes the summary JSON that the model card cites, and prints weekly MAPE for the three methods. | (stated, `#L196`) |

**Results (source: `docs/model-cards/demand-forecast.md`).**
- Weekly MAPE: flat 0.640, LightGBM 0.684, seasonal naive 0.758 (`#L28-L32`). Target 0.20 is **not met** (`#L9`).
- Champion `flat28` (`#L26`). Interval coverage 88.6% against a nominal 80% (`#L34`).
- SHAP top: `category_en` 1.16 (`#L40`). The card's reading: the model mostly memorises category levels.
- Model card's reason for choosing the flat level: the replay window has a ramp-up and a fading tail that the model extrapolates (`#L36`).

**Watch out.**
- `version = max(...)` (`#L191`) looks at every version of the registered model, not only the one this run just wrote. With two runs at the same time, the wrong version could be logged. (inferred, low risk in a single-user workspace.)
- The fold test set (`#L144`) keeps rows whose origin equals the fold origin, so each fold tests exactly one origin. Good for speed. But the card says each fold covers 28 days (`docs/model-cards/demand-forecast.md#L21`). That is true only for the horizon columns, not for real calendar days. (inferred, description only)
- Interval coverage (`#L175`) is measured on the in-sample pooled test set, after the champion was chosen on that same set. The 88.6% is therefore an optimistic check. (inferred)

**Tests.** `tests/ml/test_training_guard.py#L48-L68` covers the empty, all-zero and enough-data cases for `check_training_data`. Nothing tests the metrics or the champion logic.

### 1.3 `nb_ml_demand_score`

- **Path.** `fabric/data/nb_ml_demand_score.Notebook/notebook-content.py` (145 lines).
- **Purpose (stated, `#L13-L16`).** Forecasts 28 days per category and warehouse from the newest registered demand model. Writes `lh_ml.dbo.pred_demand_forecast` by overwrite. Applies **write-back overrides** (planners typing in a weekly quantity in an app): see `#L18-L22`.
- **Inputs.** Registered `demand_forecast` model and its `meta.json`; `lh_ml.dbo.ml_demand_features`; `lh_bronze.dbo.wb_forecast_override`, if the table exists.
- **Outputs.** `lh_ml.dbo.pred_demand_forecast`: one row per series and forecast day, with `forecast_qty`, interval bounds, `override_qty`, `final_qty`, `model_version`.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L23` | Rules for overrides and run order. | (stated) |
| Imports, setup, run ID | `#L24-L41` | Standard. `dt.UTC` requires Python 3.11 or later. | (inferred) |
| Failure log | `#L44-L51` | Shared pattern. | (stated) |
| `apply_override()` | `#L54-L69` | Maps each forecast day to its Monday (`week_start`). Looks up the weekly override for that category, warehouse and week, and divides it by 7. Days with an override get `final_qty = override / 7`. Other days keep the forecast. A missing override table gives null `override_qty`. | (stated, `#L20-L22`). The 7-day split is an assumption that the docs state, not one the data proves |
| Self-check | `#L72-L80` | Three `assert`s on synthetic rows: week of 70 becomes 10 per day, other days unchanged, empty override changes nothing. Runs on every execution. | (stated, `docs/model-cards/demand-forecast.md#L44`) |
| Load model | `#L91-L98` | Finds the newest version by number. Loads the LightGBM booster and downloads `meta.json` from the run. Raises if no model is registered. | (inferred) that the newest version is the one to serve. The model card says "scoring picks the latest registered version" (`docs/model-cards/delivery-delay.md#L57`) |
| Feature rows | `#L100-L108` | Takes the rows at the newest origin (the scoring set). Uses the feature list from `meta.json` so training and scoring stay in step. Sets categories from `meta.json`. Predicts with LightGBM, unless the champion is `flat28`. Then the flat mean is the forecast, and the version label gets `:flat28`. | (stated, `#L106-L108`) |
| Interval | `#L110-L113` | Poisson 10th and 90th percentiles around the forecast, then clipped so the bounds bracket the forecast. | (inferred) the clip guards against rounding at very small means |
| Override read | `#L115-L122` | Reads the table only if `valid_to` is in the future. Applies the override function. | (stated, `#L21`) |
| Output and write | `#L124-L138` | Builds the contract columns and casts them. Adds `scored_at`, `_updated_at`, `_run_id`. Overwrites `pred_demand_forecast`. Reads it back and prints the row count. | (stated, `#L15`) "overwrite, one run per table" |

**Watch out.**
- **Override duplicates.** `apply_override` calls `drop_duplicates` on the override rows without an order (`#L64`). If a category and week appear twice, the row kept is arbitrary. The reorder notebook keeps the newest `valid_from` (`nb_ml_reorder_run#L305-L309`). The two notebooks disagree. (verified by reading both)
- **Override category key.** The override matches `category_code` to `category_en` (`#L60`). The model card says this is "not yet verified with live rows" (`docs/model-cards/demand-forecast.md#L44`), and the Phase 8 summary lists it as a request (`docs/insights/phase8-summary.md#L38`).
- **No guard for an empty forecast.** If `last_origin` has no rows, `rows` is empty and the write creates an empty table without an error (inferred). The integration test would catch it (`tests/integration/test_ml_outputs.py#L132-L141`).

### 1.4 `nb_ml_delivery_features`

- **Path.** `fabric/data/nb_ml_delivery_features.Notebook/notebook-content.py` (169 lines).
- **Purpose (stated, `#L13-L19`).** One feature row per order, using only facts known at the time of each stage. The rules are in `#L15-L17`: never read `delay_reason`, `delivered_ts` as a feature, `delivery_days`, `delivery_status` or review data, because they leak the answer.
- **Inputs.** Gold: `fact_delivery`, `fact_order_line`, `dim_product`, `dim_geography`, `dim_warehouse`, `dim_seller`, `dim_date`.
- **Outputs.** `lh_ml.dbo.ml_delivery_features`, full overwrite (`#L160`). One row per order, with the label `late` (1 if the order arrived after the promised date; null while open).

Background for the terms in this file: **label** is the answer the model learns (here: late or not). **Leakage** means a feature that already contains the answer, which makes a model look better than it is.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L19` | Purpose and leakage rules. | (stated) |
| Imports and constants | `#L20-L27` | `SELLER_PRIOR_RATE = 0.06`, `SELLER_PRIOR_WEIGHT = 20`. | (stated, `#L27`): "shrink seller late rate towards the typical late share". The 6% prior is (inferred) from the Phase 8 late share of 5.8% (`docs/insights/phase8-summary.md#L7`) |
| Paths and logs | `#L29-L46` | Shared pattern. | (stated) |
| Gold source | `#L49-L65` | Shared pattern, checks `fact_delivery`. | (stated) |
| Reads | `#L76-L85` | Reads the Gold tables. Keeps only the columns needed, and renames coordinates for each place (warehouse, seller, customer). | (inferred) |
| Order aggregates | `#L87-L99` | Groups order lines into one row per order: units, line count, distinct sellers, weight and volume (weight times quantity), freight, order value. The category and seller are those of the line with the largest gross amount (`max_by`). | (inferred) that the largest line is the best single label for an order |
| `haversine()` | `#L102-L106` | Great-circle distance in km from two lat/lon pairs. Used for warehouse-to-customer and seller-to-customer distance. | (inferred) distance as a proxy for transit time. Phase 8 feature list (`docs/insights/phase8-eda.md#L59-L61`) |
| Base join | `#L109-L118` | Joins delivery to orders, the ship-to customer location, warehouse and seller locations, purchase-date flags, and the promised date. The `.drop("geography_key")` removes the duplicate key column from the customer join. | (inferred) |
| Warehouse backlog window | `#L120-L121` | Counts orders at the same warehouse in the 48 hours before each order (`rangeBetween(-172800, -1)`). | (stated, `#L120`): "warehouse backlog proxy" |
| Feature columns | `#L123-L138` | `promised_days` (days from purchase to promise). Distances. `weekday` (Spark: Sunday = 1), `hour`, `month`, `is_holiday`, `is_peak` (Q4 or Black Friday week). `handling_hours` and `carrier_known` (set only after handover, `#L134`). `late` (1 if not on time, null if not yet known). | (stated, `#L134`): "handover features: null until the parcel is handed over" |
| Seller history | `#L140-L151` | For each order, the share of the seller's earlier orders that were late. Joins only orders delivered **before** this order was placed. Count and late sum are shrunk: `(late + 0.06*20) / (n + 20)`. | (stated, `#L16-L17`): history counts only orders delivered before the order was placed (the leakage rule). Shrinkage (inferred): a seller with two late orders should not look 100% late |
| Output | `#L153-L162` | Keeps the listed columns, adds `_features_at`, overwrites the table, reads back and prints counts. | (stated) |

**Watch out.**
- **`pick_to_ship_hours`** is in the output list (`#L158`) and the shipped model uses it (`nb_ml_delivery_train#L54`), but this file never defines it. It must come from Gold `fact_delivery`. The data agent and `nb_ai_explain_anomaly` read it from there (`fabric/ai/nb_ai_explain_anomaly.Notebook/notebook-content.py#L93`). (verified by reading usages; not checked against the Gold schema, verify.)
- **Seller history join cost.** The history is a self join on seller with a range condition (`#L144`). On a large Gold table this can be slow (inferred). It is fine for the 11k-order test window in the model card.
- **Warehouse window ties.** The window range is in seconds on `purchase_ts`. Orders with the same timestamp are not counted (inferred, minor).

**Tests.** No direct test of this notebook.

### 1.5 `nb_ml_delivery_train`

- **Path.** `fabric/data/nb_ml_delivery_train.Notebook/notebook-content.py` (207 lines).
- **Purpose (stated, `#L13-L21`).** Two LightGBM classifiers (binary: late or not), one per **stage**. Stage `purchase` uses only what is known at purchase. Stage `shipped` adds handling hours, pick-to-ship hours and the carrier (known at handover). Both are tracked in MLflow and registered.
- **Inputs.** `lh_ml.dbo.ml_delivery_features`.
- **Outputs.** MLflow experiment `shoppulse-delivery-delay`. Registered models `delivery_delay_purchase` and `delivery_delay_shipped`. Each run has `meta.json` (features, categories, risk bands) and `folds.json`. Summary JSON in `lh_ml/Files/ml_logs`.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L21` | Stages, time-split rule, training-row rule. | (stated) |
| Imports and constants | `#L22-L48` | `N_FOLDS = 4`. `CENSOR_DAYS = 30`. `BULK_FRACTION = 0.25`. `TARGET_AUC = 0.75`. `MIN_ROWS = 200`, `MIN_LATE = 20`. Hyperparameters: 300 trees, 15 leaves, minimum 30 rows per leaf. | (stated) for the constants, see the header and `docs/model-cards/delivery-delay.md#L9-L10`. Hyperparameters (inferred) |
| Feature lists | `#L50-L56` | `PURCHASE` = promised days, units, lines, sellers, weight, volume, freight, value, distances, weekday, hour, holiday, peak, backlog, seller history, and the four categorical columns. `SHIPPED` = PURCHASE plus `handling_hours`, `pick_to_ship_hours`, `carrier_key`. | (stated) the EDA's candidate list (`docs/insights/phase8-eda.md#L59-L61`). Excluded list (`#L66`): delay reason, delivered time, delivery days, status, review data |
| Paths, logs, MLflow | `#L58-L71` | Shared pattern. | (stated) |
| Load and window | `#L82-L91` | Reads features. `bulk_start` = first day with at least 25% of the 90th-percentile daily orders. `cutoff` = last delivery minus 30 days. Keeps labelled orders inside that window, sorted by purchase time. | (stated, `#L18-L20`): the first weeks hold only already-open orders (nearly all late) and orders near the end could look on time because late ones are not yet delivered |
| Data guard | `#L94-L113` | `check_training_data()`: at least 200 rows, at least one on-time row, at least 20 late rows. Raises before anything is registered. Called for all stages before any training (`#L141-L142`). | (stated, `#L95`): "Registers no model" on failure |
| Helpers | `#L116-L130` | `prepare()` sets fixed categories. `fit()` trains. `top_shap()` gives the mean absolute SHAP per feature. | (inferred) |
| Stage loop: data | `#L145-L151` | For `shipped`, keeps only orders with a carrier known. Builds category lists from the data, labels `y`, prepares `X`. | (stated, `#L16`) |
| Folds | `#L153-L171` | Cuts time-ordered rows into 5 chunks (`linspace`). Chunk 0 is training only. Fold k (k = 1 to 4) trains on everything before chunk k and tests on chunk k (expanding window). Logs AUC, PR-AUC, log loss and Brier score for each fold. | (stated, `#L17`) "expanding window ... never random". Metric names: AUC = area under the ROC curve (1.0 is perfect, 0.5 is chance). PR-AUC = area under the precision-recall curve, better for rare positives. Log loss and Brier = probability error (lower is better) |
| Summary metrics | `#L172-L176` | Mean AUC, minimum AUC, mean PR-AUC, and the flag `meets_target`. The flag is logged but **does not gate registration**. | (inferred) |
| Final fit and bands | `#L178-L183` | Refits on all rows. Risk bands are quantiles of the out-of-fold scores: 80th percentile = medium, 95th = high. | (stated, `#L181`): "top 5% = high, next 15% = medium" |
| Artifacts and register | `#L184-L194` | Writes `meta.json` and `folds.json`. Tags the run. Registers the model. Stores the summary per stage. | (inferred) |
| Summary file and print | `#L196-L200` | Writes the JSON the model cards cite. Prints a pass or fail line per stage. | (stated, `#L197`) |

**Results (source: `docs/model-cards/delivery-delay.md`).**
- Shipped stage: fold AUC 0.698, 0.831, 0.834, 0.896; mean 0.815; target 0.75 met (`#L25`).
- Purchase stage: fold AUC 0.617, 0.663, 0.730, 0.787; mean 0.699; target **not met** (`#L26`).
- Decision by the product owner: the 0.75 target applies to the shipped stage only (`#L30`).
- SHAP shipped top: `promised_days` 0.90, `handling_hours` 0.45 (`#L38`). Purchase top: `promised_days` 0.70, `category_en` 0.34 (`#L39`).
- Related finding: late share is 5.8%, and lateness rises with handover time (`docs/insights/phase8-summary.md#L7-L9`).

**Watch out.**
- **Gate versus no gate.** The demand model only becomes champion if it beats the baseline (`nb_ml_demand_train#L165-L171`). The delivery models are always registered and scored, even when the purchase model misses its target. The decision is written down (`delivery-delay.md#L30`), but the code has no gate. (inferred: an intentional choice, but worth knowing.)
- **Single-class fold.** Each fold's test chunk is only checked in total, not for both classes. `roc_auc_score` raises an error when a test chunk has one class (sklearn behaviour, (inferred) from the library). The guard at `#L94-L113` checks the whole set, not each fold. A rare late window could crash a run late in the process, after some work is done.
- **`late` from `astype(bool)`.** Not here. See `nb_ml_carrier_rank` below.
- **Hyperparameters.** The parameters are fixed in code. There is no record of how they were chosen (inferred).

**Tests.** `tests/ml/test_training_guard.py#L23-L45` covers the guard for delivery (empty set, one class, too few late rows, enough rows).

### 1.6 `nb_ml_delivery_score`

- **Path.** `fabric/data/nb_ml_delivery_score.Notebook/notebook-content.py` (117 lines).
- **Purpose (stated, `#L13-L18`).** Scores every open order with the right stage model, and MERGEs into `lh_ml.dbo.pred_delivery_delay` on `delivery_key`. Rows of orders that later close keep their last score.
- **Inputs.** `ml_delivery_features`; the two registered models and their `meta.json`.
- **Outputs.** `lh_ml.dbo.pred_delivery_delay`: `late_probability`, `risk_band` (low, medium, high), `top_factor` (the feature with the largest SHAP value for that order), `scoring_stage`, `model_version`.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L18` | Purpose and idempotency. | (stated) |
| Constants | `#L30-L31` | Open states: `open`, `picked`, `packed`, `shipped`. Model names by stage. | (stated) |
| Setup and log | `#L33-L47` | Standard. | (stated) |
| Load open orders | `#L58-L60` | Reads features where `delivery_status` is in the open list. | (stated, `#L14`) |
| Stage loop | `#L62-L88` | For each stage: loads the newest registered model and its `meta.json`. Routes orders: those with `shipped_ts` go to the shipped model, the rest to the purchase model (`#L72`). Builds `X` in the training column order. Unseen categories become NaN (`#L77`). Predicts probability and SHAP contributions. Assigns the risk band with `pd.cut` on the stored thresholds. Picks the feature with the largest absolute SHAP value (`#L86`). | (stated, `#L77`): "unseen value -> NaN". Band thresholds are the out-of-fold quantiles from training (stated) |
| Stack and types | `#L90-L100` | Joins the stages into one frame. Casts keys to bigint or int, and adds the run timestamps. | (inferred) casts match the table contract |
| MERGE | `#L102-L109` | MERGE on `delivery_key` when the table exists (`whenMatchedUpdateAll`). Otherwise write as new. | (stated, `#L16`): "MERGEs into ... on delivery_key" |
| Print | `#L110` | Counts by stage and band. | (inferred) |

**Watch out.**
- **Empty open set crashes.** If no order is open, `rows.empty` skips both stages (`#L73-L74`), `parts` stays empty, and `pd.concat(parts)` at `#L90` raises "No objects to concatenate" (pandas behaviour, (inferred) from the library). That would happen on a quiet day in a small environment. Verify.
- **Two predictions per stage.** The booster is called twice (`#L78-L79`): once for probability and once for SHAP. Works, but doubles compute (inferred, minor).
- **Shipped means open.** The "open" list includes `shipped` (`#L30`). `nb_ai_explain_anomaly` counts open orders with a shorter list that excludes `shipped` (`fabric/ai/nb_ai_explain_anomaly.Notebook/notebook-content.py#L92`). The two counts will differ, and the difference is not written down. (verified by reading both)
- **Rows keep their last score.** A closed order keeps its last score, so the table holds scores for orders that are no longer open. This is stated, but the integration test checks only that every open order has a score (`tests/integration/test_ml_outputs.py#L118-L129`).

### 1.7 `nb_ml_carrier_rank`

- **Path.** `fabric/data/nb_ml_carrier_rank.Notebook/notebook-content.py` (193 lines).
- **Purpose (stated, `#L13-L18`).** Not a model. For each Bundesland (federal state, `dim_geography.region_code`) and carrier, it measures how often parcels are late and how many days late on average. It shrinks small cells towards the carrier's overall average, then ranks carriers per region. Rank 1 = recommended.
- **Inputs.** Gold: `fact_delivery`, `dim_geography`, `dim_date`.
- **Outputs.** `lh_ml.dbo.rec_carrier`, overwrite. Rows per region and carrier, with `expected_late_rate`, `expected_delay_days`, `cost_eur_per_parcel` (always null), `score`, `carrier_rank`, `is_recommended`, `current_share`, `model_version = carrier_rank/1`.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L23` | Shrinkage weight, cost assumption, hold-out design, source rule. | (stated) |
| Constants | `#L34-L40` | `SHRINK_N = 20`. `CENSOR_DAYS = 30`. `HOLDOUT_SHARE = 0.30`. `COST_FACTOR` empty dict. | (stated, `#L16-L17`): "there is no carrier cost source yet" |
| Setup and Gold | `#L42-L80` | Shared pattern. | (stated) |
| Load | `#L91-L96` | Delivered orders with a known carrier (`carrier_key != -1`), with region and promised date. Also reads all purchase dates for the bulk window. | (stated, `#L19-L20`): same rows as the late model |
| Derived fields | `#L97-L102` | `region_code` null becomes `"unknown"`. `late` = not on time. `delay_days` = delivered time minus the end of the promised day, floored at 0. | (inferred) for the 0 floor: early delivery counts as no delay. Late flag: see the watch out below |
| Window | `#L104-L113` | Same bulk and censor rule as the delivery model. Stops with a clear message if no rows remain (`#L110-L112`). | (stated) |
| `rank_table()` | `#L116-L129` | Per region and carrier: count, late count, delay sum. Shrinks towards the carrier's overall late rate and delay: `(sum + 20 * carrier_avg) / (n + 20)`. Score = expected delay times cost factor (1 for all). Ranks by score, then by more parcels, then by carrier key. Sets `is_recommended` for rank 1. | (stated, `#L15-L16`): "shrunk towards that carrier's overall value so small cells do not win by luck" |
| Hold-out check | `#L132-L149` | Ranks on the first 70% of orders by time. Judges the chosen carrier on the last 30%, weighting regions by parcels. Requires at least 5 hold-out parcels in a region (`#L139`). | (stated, `#L19-L21`) |
| Final and in-sample | `#L158-L166` | Ranks all data. Computes the expected delay per parcel for today's mix and for the rank-1 choice. | (inferred) the in-sample number is descriptive only |
| Output and write | `#L167-L179` | Overwrites `rec_carrier`. Reads back. | (stated) |
| Summary | `#L181-L186` | Writes the summary JSON with the hold-out numbers the model card cites. | (stated) |

**Results (source: `docs/model-cards/carrier.md`).**
- Hold-out late rate: actual mix 2.98%, recommended carriers 2.36% (`#L21-L24`).
- Card's own reading: "not statistically solid; do not expect it to repeat" (`#L30`), because the simulation assigns carriers by hashing the order id (`docs/insights/phase8-eda.md#L53-L55`).

**Watch out.**
- **Null becomes late.** `late = ~is_on_time.astype(bool)` (`#L100`). In pandas, `astype(bool)` on a null object value gives False, so `~` gives True, which means late. Delivery features keep null as null (`nb_ml_delivery_features#L137-L138`). Rows here are all delivered, so this should not fire, but if a delivered row has a null `is_on_time`, it would count as late. (verified by reading; occurrence not checked, verify.)
- **Cost is zero in practice.** `cost_eur_per_parcel` is always null (`#L170`), and the factor is 1 (`#L123`). The score is only delay. The card says so (`carrier.md#L9-L11`).
- **Recommendation with no evidence.** The rank-1 pick is written to the table and the planning views, even though the data holds no real carrier effect (`docs/insights/phase8-eda.md#L53-L55`). The card and the notebook say it, but the table itself carries no flag.

### 1.8 `nb_ml_reorder_run`

- **Path.** `fabric/data/nb_ml_reorder_run.Notebook/notebook-content.py` (359 lines). The longest file in this part.
- **Purpose (stated, `#L13-L31`).** Two steps in one notebook. (1) A **simulation** replays the last 21 days of real demand, once with the current rule and once with each candidate service level, to choose the level. (2) `rec_reorder` computes a reorder point, safety stock, order-up-to level and recommended quantity for each warehouse and product from today's balances, forecasts and any override.
- **Background terms.** A **reorder point** (`s`) is the stock level that triggers an order. **Order-up-to** (`S`) is the level an order fills to. **Safety stock** is the buffer above expected lead-time demand. **Lead time** is the days between ordering and arrival. **Service level** is the probability of not running out during the lead time. **Negative binomial** is a count distribution for demand that varies more than Poisson (variance above the mean). **Dispersion** (phi) is the measured extra variance.
- **Inputs.** `lh_gold`: `fact_stock_snapshot`, `fact_order_line`, `dim_product`, `dim_warehouse`. `lh_ml.dbo.pred_demand_forecast` (must exist). `lh_bronze.dbo.wb_reorder_policy` (optional).
- **Outputs.** `lh_ml.dbo.rec_reorder` (overwrite). MLflow experiment `shoppulse-reorder`, run `reorder_simulation`. Summary JSON with a content hash.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L31` | Method, assumptions and sources. | (stated) |
| Imports and constants | `#L32-L56` | `HOLDOUT_DAYS = 21`. `SERVICE_GRID` from 0.80 to 0.9999. `SEEDS = 10`. `STOCK_TOLERANCE = 1.01`. `LEAD_DAYS = 2`, `LEAD_VAR = 2/3` (uniform 1 to 3 days has variance 2/3). `CYCLE_DAYS = 7`. `SHARE_PRIOR = 0.5`. Baseline `s=1, S=6`. | (stated, `#L17-L19`, `#L26-L27`); lead time is an assumption (stated, `#L26`) and matches `generator/stock.py` |
| Setup and Gold | `#L58-L97` | Shared pattern, checks `fact_stock_snapshot`. Sets the MLflow experiment. | (stated) |
| Sorted reads | `#L108-L128` | Every frame is sorted on its keys before `toPandas()`. Reason: "toPandas() order is not stable between runs, and the seeded lead-time matrix is indexed by row position (issue #133)". Current product version per product id. | (stated, `#L108-L109`) |
| Snapshot and demand | `#L116-L128` | Daily on-hand per warehouse and product, and daily units per warehouse, category and product. | (inferred) |
| Window | `#L130-L135` | Same bulk rule as the demand model. | (stated, `#L132`) |
| `balances(upto)` | `#L138-L144` | On-hand per warehouse and product on the last snapshot on or before `upto`, carried forward. Stable sort with a full tie-break. | (stated, `#L140`): "several rows per pair and day must not pick a different 'last' per run" |
| `dispersion(upto)` | `#L147-L153` | Forecast error dispersion, phi: sum of squared errors divided by sum of forecasts, for the 28-day-mean forecast on category and warehouse days. Uses `shift(1)` so a day's forecast excludes that day. Floored at 1. | (stated, `#L148`). Why a ratio: (inferred) a variance-to-mean ratio, the standard quick check for overdispersion |
| `plan(pairs, upto, phi, level)` | `#L156-L173` | Demand rate per pair, `lam` = category and warehouse level per day times the product's share. Share = `(u_p + 0.5) / (u_c + 0.5 * n_c)`, so shares within a category add to 1. Pair dispersion `phi_p = 1 + share * (phi - 1)`. | (stated, `#L24-L25`) the formula. Shrinking the share with pseudo-units (stated, `#L55`) |
| `levels(p, service)` | `#L176-L191` | Reorder point = service-level quantile of lead-time demand. Mean `lam * L`, variance `L * phi_p * lam + lam^2 * varL`. If the variance is above the mean, use negative binomial (converted to scipy's `n` and `p`). Otherwise Poisson. Safety stock = reorder point minus rounded mean demand. Order-up-to = reorder point plus max(1, ceil(lam * 7)). | (stated, `#L176-L179`): a normal approximation "rounds nearly everything to 0". Order-up-to rule (stated, `#L29`) |
| `simulate()` | `#L202-L233` | Replays demand day by day for each pair. Reorder when on-hand is at or below `s`, with no order already pending and `S` above on-hand. Lead time comes from a seeded matrix. Orders arrive at the start of their day, then sales happen. Unmet demand is lost. No emergency receipts. Returns fill rate, short units, stock-out days and average stock. | (stated, `#L16`): "No emergency receipts: unmet demand is lost and counted as a stock-out" |
| Hold-out setup | `#L236-L246` | Origin = end minus 21 days. Plans at the origin, using only earlier data. Builds the demand matrix for the 21 days after origin. | (stated, `#L14-L16`) |
| Policies | `#L247-L250` | Baseline `(s=1, S=6)`. For each service level, `(rop, smax)` from `levels()`. | (stated, `#L56`) |
| Seeded runs | `#L252-L259` | For each of 10 seeds, the same lead-time draws for every policy. Averages the results. Counts the share of draws where a policy has fewer short units than the baseline. | (stated, `#L17-L19`, `#L251`) |
| Choose level | `#L260-L262` | Chooses the highest service level whose average stock is within 1% of the baseline. If none qualifies, falls back to the lowest level (0.80). | (stated, `#L18-L19`): "the highest one whose average stock does not exceed the baseline's" (the fallback is not stated) |
| Simulation log | `#L269-L277` | Logs parameters and simulation metrics to MLflow. Replaces dots in names because (stated) "the MLflow endpoint rejected dotted keys". | (stated, `#L273`) |
| Current levels | `#L289-L301` | Balances today, phi at the end of the window, forecast level per warehouse and category = mean of `final_qty` over the 28 days (so overrides flow in). Levels at the chosen service level. Marks `policy_source = "model"`. | (stated, `#L20-L21`) |
| Policy override | `#L303-L316` | If `wb_reorder_policy` has a current row for the warehouse and product, its levels replace the computed ones and `policy_source` becomes `wb_reorder_policy`. For duplicates, the newest `valid_from` wins (`#L308-L309`). | (stated, `#L22`) |
| Quantity | `#L317-L318` | Recommended quantity = order-up-to minus on-hand when on-hand is at or below the reorder point, otherwise 0. Negative on-hand is clipped to 0 first. | (stated, model card `reorder.md#L13`) |
| Output and write | `#L321-L338` | Casts the contract columns. Overwrites `rec_reorder`. Reads back and prints counts. | (stated) |
| Content hash | `#L340-L343` | SHA-256 of the table content, leaving out run columns, to check reproducibility. | (stated, `#L340`): issue #133 |
| Summary | `#L345-L352` | Writes the JSON that the model card and the PR cite. | (stated) |

**Results (source: `docs/model-cards/reorder.md`).**
- Baseline `(s=1, S=6)`: 54.4 units short. Recommended at service level 0.9999: 48.7 (`#L22-L23`).
- Fewer short units in 8 of 10 draws (`#L25`). Stock within +0.1% of the baseline.
- Card's reading: "the gain is small and rests on 3,052 demanded units, a 3-week hold-out" (`#L27`).
- Lead time 2 days is an assumption (`#L11`, `#L31`).

**Watch out.**
- **The Poisson branch is unreachable.** `var - mu = L * (phi_p - 1) * lam + lam^2 * varL`. `phi_p` is at least 1 (`#L172` and the floor in `#L153`), and `varL = 2/3 > 0`. So for any positive demand, `var > mu`, and the negative binomial is always used. The "Poisson without extra variance" in the docstring (`#L177-L179`) and the card (`reorder.md#L12`) describe a branch that never runs. (inferred from the algebra; not run.) The results are not wrong, but the docs misdescribe the code.
- **The chosen level is tuned on the same hold-out that is reported.** The service level is picked by looking at the 21-day window (`#L260-L262`), and the card reports that window as the result (`reorder.md#L18-L25`). The number is optimistic. The card does say "read this with care" (`#L27`). (inferred)
- **Silent fallback.** If no service level meets the stock tolerance, the code picks 0.80 without a message (`#L262`). The MLflow flag `fewer_stockouts_than_baseline` (`#L275`) would then be false, but the table still gets written. (inferred)
- **Mixed reference dates.** The current levels use the snapshot's latest date (`#L289-L290`) for balances, but the demand window end (`end`) for the plan and phi (`#L291`, `#L298`). They match only if the snapshot ends on the last demand day. (inferred)
- **Which phi?** The card's phi of 2.92 (`reorder.md#L10`) does not say which run it comes from. The hold-out phi (`phi0`) is logged (`#L270-L272`). The table uses `phi` at the end date (`#L291`). Check before quoting.
- **Stock simulator mismatch.** The baseline is described as "the current policy in the stock simulator" (`reorder.md#L18`), but the simulation itself has no emergency receipts, and the simulator does. This is noted (`docs/insights/phase8-eda.md#L49-L50`), so the comparison is only fair within the replay.
- **Overrides not exercised.** The policy-override path has no live data in the feature workspace (`reorder.md#L34`). This code path is untested.

**Tests.** None in `tests/` for the simulation or the level maths. The content-hash and reproducibility claim (`#L340-L343`) is not tested in the repo (verify, the ml-dev workflow may check it).

### 1.9 `nb_gold_load_scoring`

- **Path.** `fabric/data/nb_gold_load_scoring.Notebook/notebook-content.py` (114 lines).
- **Purpose (stated, `#L13-L17`).** Runs the six daily steps in dependency order, from one notebook, called by `pl_ml_scoring`.
- **Why one notebook and not six pipeline activities (stated, `#L14-L15`).** "F2 allows one session; a pipeline with one notebook activity per step would start six." SPEC confirms the one-session rule (`SPEC.md#L109`).
- **Inputs.** Step names, `lh_ml` outputs, `lh_silver.ops.run_log`, the variable library `vl_shoppulse`.
- **Outputs.** One row per step in `ops.run_log` (`#L96-L100`). A raised error if any step fails.

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L23` | Order, retry rules, logging, idempotency, schedule. | (stated) |
| Imports | `#L25-L30` | `notebookutils` is imported explicitly. | (inferred) |
| Constants | `#L32-L41` | Step order (`#L32-L33`). Output table per step (`#L34-L36`). Timeout 3600 s per step. Three retries. Backoff 30 s. `TRANSIENT` regex (`#L40-L41`) matches timeouts, throttling, HTTP 429 and 50x, dead Livy sessions, and the word "capacity". | (stated, `#L18-L19`): "only for transient errors" |
| Run identity | `#L43-L47` | Run ID `scoring-<timestamp>-<suffix>`. Workspace ID from the context. Environment name from the variable library (`#L45`). Paths to `lh_ml` and the run log. | (stated) for the variable library, (inferred) for the rest |
| `is_transient()` | `#L50-L51` | Regex test on the error message. | (stated, `#L18-L19`) |
| `run_steps()` | `#L54-L78` | For each step: run it. On a transient error, sleep 30, 60, then 120 seconds, then retry (up to 3 times). On any other error, or after the retries run out, log `failed` with the message and the list of skipped steps, and return. On success, log `succeeded`. The `sleep` argument is injected so tests can run without waiting. | (stated, `#L18-L22`) |
| `table_rows()` | `#L89-L93` | Row count of an output table, or `None` if it does not exist. | (stated, `#L92`) "the table may not exist yet" |
| `log_step()` | `#L96-L100` | Writes one row to `ops.run_log` with fields in the contract's order. `rows_out` = row count after the step. | (stated, `#L20`) |
| Execute | `#L103-L107` | Runs the steps through `notebookutils.notebook.run(step, 3600)`. Raises if any failed, so the pipeline shows Failed. Prints row counts. | (stated, `#L21-L22`) |

**Watch out.**
- **"One Spark session" needs checking.** The header says the steps run "in ONE Spark session" (`#L14`). The code calls `notebookutils.notebook.run` for each child notebook. (inferred) Fabric normally starts each child in its own session unless high-concurrency sessions are configured. Verify in the monitoring hub. If it is wrong, the F2 one-session rule (SPEC) is broken and the stated reason for one notebook is not the real one.
- **Run-log fields match the contract.** I checked the 12-field tuple (`#L96-L100`) against `contracts/ops/run_log.yml#L15-L26`. The order matches, so no column mix-up. Good.
- **Transient regex is broad.** It matches the word "capacity" (`#L41`), so a permanent "capacity exceeded" error is retried three times (about 3.5 minutes of waiting) before failing (inferred).
- **Skipped steps are not logged.** This is stated (`#L21`), so a failed run leaves no `run_log` row for the steps after the failure. The failure itself is logged with the skipped list.
- **Timeout arithmetic.** The pipeline timeout is 6 hours (`pl_ml_scoring` `#L9`). Six steps at 3600 s each, plus retries and backoff, can exceed that in the worst case (inferred).

**Tests.** `tests/pipelines/test_scoring_pipeline.py` (outside this part, but it tests this notebook) runs the step order, retry counts, backoff sleeps and the `is_transient` cases (`#L36-L110`).

### 1.10 `pl_ml_scoring` (pipeline)

- **Path.** `fabric/data/pl_ml_scoring.DataPipeline/pipeline-content.json` (22 lines). Platform file: `fabric/data/pl_ml_scoring.DataPipeline/.platform`.
- **Purpose (stated, `.platform` description).** "Daily scoring of the DS models after the Gold load. Runs nb_gold_load_scoring. Schedule off by default. Owner: DE1."
- **What it contains.** One activity, `Score`, of type `TridentNotebook` (`#L4-L19`). It has no dependencies, a 6-hour timeout, and **retry 0** (`#L9-L10`). Retry 0 is intentional: retries live in the notebook (stated by the test, `tests/pipelines/test_scoring_pipeline.py#L120`).
- **Wiring.** `notebookId` equals the logical ID of `nb_gold_load_scoring` (checked by the test at `#L118`). `workspaceId` is all zeros (`#L17`), which the test says means "this workspace" (`#L119`). (stated in the test) The IDs are not hard-coded in a way the deploy cannot replace. The test also says "resolved by fabric-cicd" (`#L118`).
- **Schedule.** Off by default. The schedule is set outside Git, by `python -m generator.schedule` (stated in `nb_gold_load_scoring#L24`). Reason (stated): Fabric keeps schedules outside Git.

**Watch out.**
- **Retry 0 hides a retry gap.** If the notebook itself fails before it starts (for example, the session cannot start), the pipeline does not retry. The notebook's retry logic only covers errors inside the step loop. (inferred)
- **Hard-coded GUID.** Note that `fabric/data/` has no `parameter.yml` in this snapshot. `fabric/ai/parameter.yml` exists, and so does `fabric/bi/parameter.yml`. The `notebookId` (a logical ID, not a workspace ID) may be fine, but the repo rule is that IDs come from `parameter.yml` (SPEC `#L119`). Check the deploy script before relying on it. (verify)

---

## Part 2. In-house AI (`fabric/ai/`)

The AI layer is separate from the ML layer. It runs in `shoppulse-feat-ai` on a paid F2 capacity, reads Dev Gold only, and writes only to its own `lh_ai` (stated: `docs/ai/architecture.md#L3`, `docs/ai/governance.md#L5-L7`). Review text stays in `lh_ai` (stated: `docs/ai/governance.md#L6`).

### Shared patterns in `fabric/ai/`

- **User identity.** Every AI-function notebook says it must run as a user, not as a service principal, because AI functions fail for service principals ("workload operation context missing", 9 Dec spike) (stated: `fabric/ai/nb_ai_review_enrich.Notebook/notebook-content.py#L15`; `docs/ai/README.md#L26`). This is why CI cannot run them yet (`docs/ai/README.md#L57`).
- **Feat-only guard.** The review notebooks start with `RUN_ENV = "feat"` and raise unless it is `feat`. `parameter.yml` flips it to `prod` for the Prod deploy, so the notebook raises before any read (stated: `fabric/ai/parameter.yml#L11-L12`). `tests/ai/test_prod_gold_only.py#L37-L45` checks that the guard comes before the first Bronze or Silver read.
- **Pinned model.** The model name is set in code and recorded on every row (stated: `docs/ai/architecture.md#L35-L38`). Reason (stated): "a default change cannot silently alter results" (`fabric/ai/nb_ai_review_enrich_explicit.Notebook/notebook-content.py#L16`).
- **Incremental.** Each review is processed once, using a left-anti join on its key. At most 300 (or 400) new items per run (stated: F2 is small, `#L17`).

### 2.1 `nb_ai_review_enrich` (v1, default model)

- **Path.** `fabric/ai/nb_ai_review_enrich.Notebook/notebook-content.py` (108 lines).
- **Purpose (stated, `#L13-L18`).** Adds sentiment, topic and a German translation to each review in `lh_ai.ai_review_enriched`. Then compares the result with the older Nebius labels in Silver. Kept as the "simple baseline" (stated: `fabric/ai/nb_ai_review_enrich_explicit.Notebook/notebook-content.py#L14`).
- **Inputs.** Dev `lh_bronze.shop_review` (title and message), Dev `lh_silver.review` (Nebius labels, for comparison).
- **Outputs.** `lh_ai.ai_review_enriched` (append), `lh_ai.ai_review_compare` (append, one row per run).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L18` | Purpose, user identity, incremental rule, PII rule. | (stated) |
| Guard and constants | `#L20-L26` | Source workspace is Dev. `RUN_ENV = "feat"` guard. `MAX_NEW = 300`. Seven topic labels. | (stated, `#L21`) |
| Imports and paths | `#L37-L43` | Imports the AI functions extension (`df.ai`). Builds OneLake paths for source and output. | (inferred) the library name is from the import line |
| Review text | `#L45-L50` | Joins title and message with a newline, trims whitespace, drops empty text, hashes the text, and removes duplicates by review and order. | (inferred) hash is for ordering and later checks |
| Anti-join | `#L52-L58` | Keeps reviews not yet in the output (by review and order), then orders by text hash and caps at 300. Caches the result and counts it. | (stated, `#L17`) incremental. Ordering by hash is (inferred): a stable, arbitrary order |
| Enrich | `#L69-L77` | Calls `analyze_sentiment`, `classify` with the seven topics, and `translate` to German. Keeps only rows where sentiment is not null. Appends, with `ai_model = "fabric-ai-functions"`. | (stated, `#L75`): "failed rows retry next run" |
| Compare | `#L89-L101` | Joins to Nebius labels on the same keys. Computes sentiment agreement, topic agreement and the share of "mixed" sentiment. Appends one row to the compare table. Shows a cross-tab. | (stated, `#L88`) |

**Results (source: `docs/ai/notebook-versions.md#L23-L27`).** Sentiment agreement with Nebius 94.6% (35 of 37). Topic agreement 81.1% (30 of 37). One "mixed" rating.

**Watch out.**
- **Model change does not re-run.** The anti-join keys on review and order only (`#L52-L56`). If the default model changes, existing rows keep the old label, and the `ai_model` column says `fabric-ai-functions`, which is not the model name. This is the reason v2 exists (stated: `docs/ai/notebook-versions.md#L15`).
- **Partial failures are kept.** The filter checks only `sentiment` (`#L75`). A row with a failed topic or translation but a valid sentiment is saved and never retried. (inferred)
- **Hard-coded feat guard in the file.** The guard is a constant in Git, so the notebook in Dev and the notebook in Prod differ only by the swap in `parameter.yml`. If the swap is missing, a prod run would read Dev data. `test_prod_gold_only.py#L37-L45` covers this for prod.

### 2.2 `nb_ai_review_enrich_explicit` (v2, pinned model, active)

- **Path.** `fabric/ai/nb_ai_review_enrich_explicit.Notebook/notebook-content.py` (132 lines).
- **Purpose (stated, `#L13-L16`).** Same logic as v1, but the model is pinned to `gpt-5-mini` and written into every row. The notebook says v2 is the active version.
- **Outputs.** `lh_ai.ai_review_enriched_explicit`, `lh_ai.ai_review_compare_explicit`. Separate tables from v1, so both can be compared (stated: `docs/ai/notebook-versions.md#L9`).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L21` | Says v2 is active and why. | (stated) |
| Constants | `#L23-L30` | Dev source, feat guard, `MODEL = "gpt-5-mini"`, 300 per run, seven topics. | (stated, `#L29`) |
| Pin | `#L41-L46` | Sets the deployment name and prints it. | (stated, `#L16`) |
| Paths, reviews, anti-join | `#L48-L66` | Same as v1. | (stated) |
| Enrich | `#L77-L86` | Same functions as v1. Keeps the output DataFrame (`ai_out`) so the stats can be shown later. Records the model name from the config, not a label. | (stated, `#L81`, `#L83`) |
| Compare | `#L98-L111` | Same as v1, plus the model name column. | (stated) |
| Stats | `#L122-L125` | Shows `ai_out.ai.stats`, which names the model that ran. | (stated, `#L122`) the counters read 0 and are not used for cost (stated, `#L123`) |

**Results (source: `docs/ai/notebook-versions.md#L23-L27`; `docs/ai/evaluation.md#L9-L13`).** v2 sentiment 91.9% (34 of 37), topic 89.2% (33 of 37). The card says the difference from v1 is 1 to 3 reviews, which is noise (`docs/ai/notebook-versions.md#L30`). The same model name gave different labels, possibly from non-deterministic sampling (stated, `#L31`).

**Watch out.**
- **Token cost not measured.** The stats counters read 0 (`#L123`). Cost is not known (stated: `docs/ai/evaluation.md#L38`).
- **Anti-join ignores the model.** Same issue as v1. Changing `MODEL` does not re-run old reviews.

### 2.3 `nb_ai_review_embed`

- **Path.** `fabric/ai/nb_ai_review_embed.Notebook/notebook-content.py` (132 lines).
- **Purpose (stated, `#L13-L20`).** Embeds each review text, in German (translation) and in the original Portuguese, into vectors. Runs a brute-force cosine search for ten test queries. Writes the top ten per query and text kind to an eval table.
- **Background terms.** An **embedding** is a list of numbers that represents meaning, so similar texts have similar vectors. **Cosine similarity** measures the angle between two vectors (1 = same direction). **Brute force** means comparing the query with every document, with no index. **hit@k** = share of queries with a correct answer in the top k. **MRR** (mean reciprocal rank) = average of 1 divided by the rank of the first correct answer.
- **Inputs.** `lh_ai.ai_review_enriched_explicit` (German text), Dev `lh_bronze.shop_review` (original text), and the ten queries in the notebook (`#L97-L108`).
- **Outputs.** `lh_ai.review_embedding` (vectors, no text, `#L83`). `lh_ai.ai_search_eval` (overwrite, top ten per query and kind).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L20` | PII rule, pinned model, two text kinds, labels written before the run. | (stated) |
| Guard and constants | `#L22-L29` | Feat guard. `EMB_MODEL = "text-embedding-ada-002"`. `MAX_NEW = 400`. `TOP_K = 10`. | (stated, `#L27`) pinned |
| Pin and paths | `#L40-L51` | Sets the embedding deployment. Builds output paths. | (stated) |
| Documents | `#L54-L67` | German text from the explicit enrichment table, and original text from Dev Bronze. Both are cleaned as before. Union, drop empty text, dedupe by review, order and kind. | (stated, `#L17-L18`) |
| Incremental | `#L69-L76` | Anti-join on review, order and kind. Caps at 400. | (stated, `#L19`) |
| Embed and write | `#L78-L85` | Embeds with `ai.embed`. Keeps rows with a vector. Converts to a plain array, adds the dimension, the model name and a timestamp. Appends with no text column. | (stated, `#L83`): "no text column: text stays in its source tables" |
| Print | `#L84-L85` | Counts embeddings and lists the distinct dimensions. | (inferred) |
| Queries | `#L97-L108` | Ten queries, five German and five English. Two are expected to have no match (q09 and q10). | (stated, `#L96`): labels were written before the run |
| Query embedding and model check | `#L109-L112` | Embeds the queries. Asserts that the configured model matches the constant. | (stated, `#L112`): "documents and queries must use the same model" |
| Cosine search | `#L114-L124` | Dot product with `aggregate`, divided by the product of norms. Cross-joins queries with documents. Ranks within each query and kind, keeps the top 10, and writes the eval table. Filters by model. | (inferred) the cosine formula. Brute force is the design choice, see below |
| Display | `#L125` | Shows the rank-1 rows. | (inferred) |

**Results (source: `docs/ai/evaluation.md#L25-L28`).** German translation: hit@1 75%, hit@5 100%, MRR 0.84. Original Portuguese: hit@1 88%, hit@5 100%, MRR 0.91. Random top-5 baseline 34%. The two no-match queries scored 0.76 to 0.84, as high as real answers, so a score cutoff cannot detect "no answer" (`#L33`). Labels were written by the AI Engineer, not independently (`#L34`).

**Watch out.**
- **Model change not re-embedded.** The anti-join keys on review, order and kind (`#L69-L71`), not on the model. Changing `EMB_MODEL` leaves old vectors in place. The eval filters on the model name (`#L114`), so the eval would return no rows for the new model until the table is rebuilt (inferred).
- **Cross join cost.** The search cross-joins all documents with all queries (`#L117`). Fine for 37 reviews. The full Prod replay would have thousands (`docs/ai/notebook-versions.md#L33`). (inferred scaling)
- **Empty eval for a query.** If no vector exists for a kind, the rank-1 display is empty, but nothing fails. The scoring script (`score_search.py`) does fail on a query with no rows (see below).
- **Labels live outside the notebook.** The query ids and their expected labels are in `tests/ai/search_labels.yml`. The notebook comment points to `tests/ai/search_queries.yml` (`#L20`), but that file is not in the snapshot. The comment is stale. The test checks that the ids match (`tests/ai/test_search_labels.py#L23-L26`).
- **Odd import style.** `Window` is imported through `__import__` inside a lambda (`#L119-L120`). It works. It is hard to read, and a reviewer should ask for a plain import.

### 2.4 `nb_ai_explain_anomaly`

- **Path.** `fabric/ai/nb_ai_explain_anomaly.Notebook/notebook-content.py` (140 lines).
- **Purpose (stated, `#L13-L19`).** Called by an alert (Activator, Fabric's rules engine) with one anomaly row. Writes one row to `lh_ai.ai_alert`. Returns JSON with `send` (true or false) and an explanation. The explanation is a **template** built from Gold context, optionally rewritten by Fabric AI. The stated rule: "The cause is a hypothesis from context, never a confirmed fact."
- **Status.** `docs/ai/alert.md#L3`: "built ... rules created stopped, not yet run end to end". `docs/ai/architecture.md#L57`: "AI alert on anomalies (#108, waiting on #95)" is listed under "Not built". These two docs disagree (see watch out).
- **Inputs.** Parameters from the alert: `anomaly_ts`, `warehouse_code`, `orders`, `baseline`, `score`, `flag` (`#L28-L34`). Gold: `dim_warehouse`, `fact_delivery`, `dim_carrier`. Existing `ai_alert` rows, for suppression.
- **Outputs.** One row in `lh_ai.ai_alert` (append, every call). The notebook exit value (`#L133`).

| Block | Lines | What it does | Why (label) |
|---|---|---|---|
| Header | `#L13-L20` | Caller, storm guard, template and AI rewrite, PII rule. | (stated) |
| Parameters cell | `#L11`, `#L22-L34` | Marked as the parameters cell, so the caller can override. Default values are sample values for testing (for example `HAM`, `flag = 1`). | (stated, `#L11`) and the test checks the cell (`tests/ai/test_explain_anomaly_nb.py#L7-L10`) |
| Setup | `#L45-L56` | Imports. Paths. Current time in UTC. `kind_word` = "spike" if flag > 0 else "drop". | (inferred) |
| `suppressed()` | `#L59-L63` | True if a **sent** alert exists for the same metric and warehouse within the last 30 minutes. | (stated, `#L16`): "at most one alert per metric and warehouse per SUPPRESS_MINUTES" (30) |
| `template()` | `#L66-L77` | Three sentences: what happened (orders in the minute and the ratio to baseline), where (open orders at the warehouse, pick-to-ship hours if known), likely cause. The cause starts "Likely cause (hypothesis from context, not confirmed)". Spike = a burst or test injection. Drop = an upstream interruption. | (stated, `#L19`) and `docs/ai/alert.md#L17` |
| Warehouse context | `#L88-L89` | Looks up the warehouse key and name. Falls back to the code if not found. | (inferred) |
| Gold context | `#L90-L99` | Warehouse facts: open orders (states open, picked, packed), average pick-to-ship hours for the warehouse and for all, top three carriers among open and shipped orders. | (inferred) the scope. The open-state list differs from the delivery model (see watch out) |
| Template | `#L100` | Builds the template text. | (stated) |
| AI rewrite | `#L102-L114` | If `USE_AI`, asks Fabric AI to rewrite the template in three short sentences, and keeps every number. Accepts the rewrite only if it is longer than 20 characters. On any error, keeps the template and prints the error type only. | (stated, `#L17-L18`). The instruction "Keep every number" is a prompt request, not a check |
| Storm check and row | `#L125-L131` | Reads the alerts table. `send` = not suppressed. Writes one row with a new UUID, the template or AI text, `explanation_kind` ("template" or "ai") and `ai_model`. | (stated, `#L16`): "the row is still written, send=false" |
| Exit | `#L132-L133` | Prints and exits with JSON `{send, explanation_kind, warehouse, explanation}`. The alert rule reads `send`. | (stated, `#L15`) and `tests/ai/test_explain_anomaly_nb.py#L23-L24` |

**Watch out.**
- **Template row may not write (likely, untested).** On the template path `model` is `None` (`#L100`). The row is built with `spark.createDataFrame(row, cols)` (`#L127-L131`), with no schema. PySpark normally cannot infer the type of a column that is all null, and raises. The template path is the one that runs when AI is not available, which is exactly the case under a service principal. Verify by running the notebook once as a service principal. The tests are text checks only and would not catch this.
- **Errors are hidden.** The AI rewrite's `except` prints only the exception class name (`#L113-L114`). The reason is lost, so a failing identity looks the same as a missing model. (inferred)
- **"No new facts" is not enforced.** The rewrite is accepted when it is longer than 20 characters (`#L111`). Nothing checks that the numbers match, so the rule "keep every number" is only a request to the model. (inferred)
- **Open states differ.** This notebook counts open orders as `open`, `picked`, `packed` (`#L92`), but `nb_ml_delivery_score` treats `shipped` as open too (`#L30`). The alert says "still open or waiting to ship", so this may be intentional. It is not written down. (inferred)
- **Suppression is not atomic.** Two alerts close together can both read "no sent alert" and both send. The storm guard is a read-then-write (inferred). `docs/ai/alert.md#L18` says the email rule has no second guard at all.
- **Time zones.** `created_at` is written as a timezone-aware UTC value, and compared with a cutoff built the same way. PySpark converts these using the session's time zone. Verify that the window is correct (inferred).
- **Explanation not in the email.** The email carries only raw numbers (`docs/ai/alert.md#L22`). Stated as a limit.

Test: `tests/ai/test_explain_anomaly_nb.py#L13-L29` checks the constants, the names and that no review or customer columns appear. These are text checks. They do not run the notebook.

### 2.5 `fabric/ai/parameter.yml`

- **Path.** `fabric/ai/parameter.yml` (25 lines).
- **Purpose (stated, `#L1-L4`).** The fabric-cicd find-and-replace file for `fabric/ai`. In Git the notebooks read Dev Gold. The Prod job swaps in Prod Gold, looked up by name at deploy time, so no Prod IDs are stored in the repo.
- **Rules.**
  - `SRC_WS` becomes the Prod data workspace in every notebook (`#L7-L9`).
  - `RUN_ENV = "feat"` becomes `RUN_ENV = "prod"` in notebooks (`#L13-L15`). This makes the three review notebooks raise in Prod (stated, `#L11-L12`).
  - Two IDs in the data agent are replaced (`#L18-L24`). Their values are in the file; they are not copied here.
- **Decision recorded.** "Prod AI reads Gold only; no Bronze/Silver review text in Prod; prod runs stay unscheduled" (stated, `#L12`).

**Watch out.**
- **The swap is text matching.** Each rule matches an exact string (for example `'RUN_ENV = "feat"'`). If the notebook formatting changes, the swap silently does nothing. `test_prod_gold_only.py` checks the outcome for the review notebooks (`#L37-L45`), so a silent miss would fail that test.
- **Dev workspace IDs in Git.** The data agent's workspace and lakehouse IDs are written into the repo (see 2.6). SPEC says IDs must come from `parameter.yml` and never be hard-coded (`SPEC.md#L119`). The data agent file is an exception that the parameter file is there to handle. (stated in the file; inconsistency with the SPEC rule is inferred)

### 2.6 `da_shoppulse.DataAgent` (Ask ShopPulse)

This is a Fabric data agent: a natural-language question goes in, the agent writes SQL over the selected Gold tables, and it answers. It is configured with files, not code.

- **Path.** `fabric/ai/da_shoppulse.DataAgent/` (folder). Files:
  - `.platform` (12 lines): item name `da_shoppulse`, description "Ask ShopPulse: questions over Gold (#107)".
  - `Files/Config/data_agent.json` (3 lines): schema reference only.
  - `Files/Config/draft/stage_config.json` (4 lines): the agent instructions, in the `aiInstructions` field (line 3).
  - `Files/Config/draft/lakehouse-tables-lh_gold/fewshots.json` (40 lines): seven example question and SQL pairs.
  - `Files/Config/draft/lakehouse-tables-lh_gold/datasource.json` (2,307 lines): the Gold data source, the table and column selection.
- **Purpose.** Answer questions about Gold in German or English, with the KPI definitions fixed in the instructions (stated: `docs/ai/data_agent_instructions.md` is the same text as `stage_config.json` line 3).
- **Inputs.** Gold `lh_gold` (SQL endpoint). **Outputs.** Answers only. It writes nothing (stated: `docs/ai/architecture.md#L31`).

**Instructions (`stage_config.json#L3`).** The text sets:
- The persona and users (store, fulfilment, customer-service managers).
- Language: answer in the question's language.
- "Use only the Gold lakehouse tables. Never invent numbers."
- KPI definitions: GMV gross and net, orders, OTIF %, on-time %, late share, delivery days, pick-to-ship hours, return rate, negative review share, stock on hand. The definitions are stated to match the Power BI semantic model.
- Modelling rules: date keys are integers, `-1` means unknown or not yet, dimension key `-1` is excluded from carrier rankings, SCD2 dimensions use `is_current = 1`, and personal data is refused.
- Answer style: number first, round percentages to one decimal and EUR to two.

**Reasons (stated).** The instructions were changed after the first test. The first run refused the return-rate question ("cannot be calculated") and gave a negative review share with a different denominator. The fixes say: state 0% when there are no returns, and always state the denominator (`docs/ai/README.md#L46-L48`). Test results are in `docs/ai/README.md#L38-L53`.

**Few-shots (`fewshots.json`).** Seven pairs, each a question and a T-SQL query: OTIF rate, carrier on-time ranking, late share by Bundesland (at least 10 orders), return rate, top categories by gross, negative share, and complaint topics. Each has a fixed `id`. No test reads this file. The only check is the Gold-only text search in `tests/ai/test_prod_gold_only.py#L55-L58`. The 12-question set in `docs/ai/question_set.yml` is checked by `tests/ai/test_question_set.py`, a separate file.

**Datasource (`datasource.json`).**
- Type `lakehouse_tables`, display name `lh_gold`, workspace and artifact IDs at `#L3-L4` (not copied here).
- Instructions for the source at `#L5`: star schema in `dbo`, the facts, date keys, Bundesland via `ship_to_geography_key`, booleans as bits, `-1` as unknown.
- **Tables selected (14).** `fact_order_line`, `fact_delivery`, `fact_review`, `fact_return`, `fact_payment`, `fact_stock_snapshot`, `dim_date`, `dim_time`, `dim_warehouse`, `dim_product`, `dim_seller`, `dim_customer`, `dim_geography`, `dim_carrier`.
- **Tables not selected (5).** `_quarantine_fact_return`, `pred_delivery_delay`, `pred_demand_forecast`, `rec_carrier`, `rec_reorder`. So the agent cannot answer ML questions. (verified from the `is_selected` flags, (inferred) that this is intended)
- Column counts in the file (for example `fact_delivery` 26, `fact_review` 14, `rec_reorder` 16) were read from the JSON. I did not compare them with `contracts/gold/*.yml`.

**Watch out.**
- **Return rate uses different units.** The definition is `SUM(fact_return.quantity) / COUNT(*) of fact_order_line` (`stage_config.json#L3`; `fewshots.json` query 4). The top is returned units, the bottom is order lines. The ratio is not a true return rate unless units equal lines, which the demand card says is the case (`docs/model-cards/demand-forecast.md#L14`). (inferred)
- **Location detail.** The selected columns include `postal_code`, `city`, `lat` and `lon` from `dim_geography`, and `customer_pseudo_id`, `geography_key` and `first_order_date` from `dim_customer`. These are quasi-identifiers (could narrow down a person when combined). The rule is "no personal data" (`stage_config.json#L3`). Whether postal-code level counts are acceptable is a privacy call for the product owner. (inferred)
- **Top-three question.** The few-shot for "which three categories" (`fewshots.json#L26-L27`) has no `LIMIT`, so the example returns all categories. The agent has to pick three itself. Harmless, but the example does not show the pattern the question asks for. (verified by reading)
- **Hard-coded IDs.** The workspace and lakehouse IDs are in `datasource.json` and in `parameter.yml` (see 2.5). SPEC says not to hard-code IDs (`SPEC.md#L119`).
- **Gold-only check is textual.** `test_data_agent_source_is_gold_only` (`tests/ai/test_prod_gold_only.py#L55-L58`) searches the JSON for `lh_bronze` or `lh_silver`. It does not check which tables are selected.
- **Agent model is not recorded.** The agent's model is Microsoft-managed and cannot be pinned or recorded (stated: `docs/ai/architecture.md#L39`, `docs/ai/governance.md#L9`).

---

## Part 3. Tests and evaluation scripts

### 3.1 `tests/ml/test_training_guard.py` (68 lines)

- **Purpose (stated, `#L1`).** The training guards in `nb_ml_delivery_train` and `nb_ml_demand_train` (issue #136).
- **How.** Reads the notebook source, keeps only `check_training_data` and the named constants, and runs them with no Spark (`#L11-L20`). This avoids needing a cluster, but it ties the test to the notebook's source text (inferred).
- **Tests.** Delivery: empty set, one class only, too few late rows, enough rows (`#L27-L45`). Demand: empty set, all-zero target, enough rows (`#L54-L68`).

**Watch out.** The test loads the function by parsing the notebook. Renaming the function or its constants breaks the test in a way that looks like a logic error (inferred).

### 3.2 `tests/ai/test_explain_anomaly_nb.py` (29 lines)

- **Purpose (stated, `#L1`).** Static checks on `nb_ai_explain_anomaly` (issue #108): parameter cell and defaults (`#L7-L10`), storm guard values (`#L13-L15`), template fallback (`#L18-L20`), exit value (`#L23-L24`), no review or customer columns (`#L27-L29`).

**Watch out.** These are string searches on the notebook text. They do not run the notebook, so they cannot catch the template-path issue in 2.4.

### 3.3 `tests/ai/test_prod_gold_only.py` (58 lines)

- **Purpose (stated, `#L1`).** Issue #141: Prod AI reads Gold only.
- **How.** Applies the real `parameter.yml` swaps to each notebook (`#L14-L19`). Strips comment lines (`#L26-L27`). Checks: in feat, the guard is open (`#L30-L34`); in prod, each review notebook has the guard flipped and placed before the first Bronze or Silver read (`#L37-L45`); other notebooks never touch Bronze or Silver in prod (`#L48-L52`); the data agent JSON has no Bronze or Silver reference (`#L55-L58`).

**Strength.** This is the best test in the AI part: it runs the real replacements. **Watch out.** The check for "non-Gold read" is a regex on words (`lh_bronze`, `lh_silver`, `shop_review`, `silver.review`). A new Silver table with another name would slip through (inferred).

### 3.4 `tests/ai/test_question_set.py` (32 lines)

- **Purpose (stated, `#L1`).** Static checks on `docs/ai/question_set.yml` (issue #107).
- **Checks.** Twelve unique questions (`#L9-L11`). Each has text and a read-only `SELECT` (`#L14-L20`). Six or more in each language (`#L23-L25`). Only Gold `fact_` and `dim_` tables are referenced (`#L28-L32`).

**Watch out.** The Gold check only looks at tokens that start with `dbo.`. A query that uses an unqualified table name would not be checked (inferred). The check also splits on spaces, so `dbo.fact_x,` with a comma is handled differently (inferred, minor).

### 3.5 `tests/ai/test_search_labels.py` (51 lines) and `tests/ai/search_labels.yml` (14 lines)

- **Purpose (stated, `#L1`).** Keeps the review-search labels and the notebook's query list in step (issue #106).
- **Checks.** Ten queries, two with no match (`#L12-L14`). Ids are eight hex characters (`#L17-L20`). Query ids and languages in the notebook match the labels (`#L23-L26`). Model pinned and recorded (`#L29-L32`). The embedding table has no text column (`#L35-L37`). The scorer's maths on a small example (`#L40-L50`).
- **Labels.** `search_labels.yml` is written before the first run, judged from the German translations (stated, `#L1-L3`). Labels hold eight-character review id prefixes, which the file says are not personal text. This document does not copy them; see the file, `#L5-L14`.

**Watch out.**
- The "no text column" test (`#L35-L37`) splits the notebook text at `e.write.format` and looks for the word "text" in the select. It is a string check. It passes for the current code (verified by reading). It would not catch text added in a different place.
- The labels were written and judged by the same AI Engineer agent (stated, `docs/ai/evaluation.md#L34`). No second label source.

### 3.6 `tests/ai/score_search.py` (110 lines)

- **Purpose (stated, `#L1-L5`).** Reads the eval table through a Livy session (the Spark REST API) as `sp-agent-ai`, scores it against the labels, and writes `docs/ai/search_eval.json`.
- **Method.** Builds hit@1, hit@5, MRR, and a random-chance baseline. The baseline is the chance that a random top 5 misses every relevant document, computed by `_miss()` (`#L85-L90`), which is a hypergeometric product. `score()` covers each text kind separately (`#L60-L82`).

**Watch out.**
- **Output file not in the snapshot.** The docstring says it writes `docs/ai/search_eval.json` (`#L4`), but that file is not in `6d52c45`. The results are quoted from `docs/ai/evaluation.md` instead.
- **Crash on an empty query.** If a query has no rows for a kind, `top1` is `None`, and `sum(v["top1"] ...)` (`#L78`) raises `TypeError` (inferred).
- **Polling without a limit.** The loop waits for the statement to finish with no timeout (`#L49-L53`). A hung Livy statement hangs the script. The session start has a 20-minute limit (`#L39-L40`) but the statement does not.
- **Session cleanup.** The Livy session is deleted in `finally` (`#L56-L57`). Good, given the one-session rule (stated in `SPEC.md#L109`).

### 3.7 `tests/ai/run_question_set.py` (79 lines)

- **Purpose (stated, `#L1-L5`).** Computes the expected answers for the question set from Dev Gold through one Livy session, writes `docs/ai/question_set_expected.json`, and stops the session.
- **Method.** Loads each Gold table used by the questions as a temp view (`#L42-L44`). Runs each question's SQL and keeps the first five rows (`#L46-L48`). Prints one JSON line and writes the file (`#L69-L70`).

**Watch out.**
- **No timeout on the statement** (`#L59-L63`). Same as the score script.
- **Only five rows kept.** `limit(5)` (`#L48`). The expected file therefore cannot show a total for a question that returns many rows, only its first five. The docs say "expected answer = first row" (`docs/ai/question_set.yml#L2`).
- **Secrets file.** The script reads a secrets file path from the command line (`#L31`). I did not read that file. The script itself does not print the secret values.

### 3.8 Cross-references outside this part (not walked through here)

- `tests/pipelines/test_scoring_pipeline.py` (`#L36-L131`): step order, retry counts, backoff sleeps, `is_transient` cases, and the pipeline wiring. This is the main test of the orchestration in Part 1.
- `tests/integration/test_ml_outputs.py` (`#L55-L166`): deployed `lh_ml` tables match their contracts, keys resolve, forecasts have 28 days per series, one recommended carrier per region, reorder rows use the current product version. Runs only when `SHOPPULSE_IT_WORKSPACE` is set (`#L26-L27`). The ML-Dev workflow runs it after two pipeline runs (`.github/workflows/ml-dev.yml#L60-L67`).
- `tests/ci/test_deploy_ai.py`: checks the AI deployment targets and the Prod parameter rules.
- `tests/ci/test_keep_ml_items.py`: checks the list of ML items to keep in Dev matches the notebook names.

---

## Part 4. Results at a glance (with sources)

| Result | Value | Source |
|---|---|---|
| Delivery late model, shipped stage, mean AUC | 0.815 (target 0.75, met) | `docs/model-cards/delivery-delay.md#L25` |
| Delivery late model, purchase stage, mean AUC | 0.699 (target not met, accepted as a rough signal) | `docs/model-cards/delivery-delay.md#L26`, `#L30` |
| Late share in replay | 5.8% (652 of 11,305) | `docs/insights/phase8-summary.md#L7` |
| Demand forecast, weekly MAPE: flat / LightGBM / seasonal naive | 0.640 / 0.684 / 0.758 (target 0.20 not met) | `docs/model-cards/demand-forecast.md#L28-L32` |
| Reorder simulation, units short: baseline / recommended (0.9999) | 54.4 / 48.7 over 21 days, 3,052 units demanded | `docs/model-cards/reorder.md#L20-L25` |
| Carrier hold-out, late rate: actual mix / recommended | 2.98% / 2.36% (not statistically solid) | `docs/model-cards/carrier.md#L21-L30` |
| Review enrichment agreement with Nebius, v1 / v2 | sentiment 94.6% / 91.9%; topic 81.1% / 89.2% (37 reviews) | `docs/ai/notebook-versions.md#L23-L27` |
| Review search, German / Portuguese, hit@1 and hit@5 | 75% / 88%; 100% / 100%; MRR 0.84 / 0.91; random hit@5 34% | `docs/ai/evaluation.md#L25-L28` |
| Ask ShopPulse, first run / after fixes | 10 of 12 / 12 of 12 (only Q5, Q7, Q9 re-asked) | `docs/ai/README.md#L53` |

Two notes on these numbers. The Dev and feature samples are small (37 reviews, 12 questions, about 7 weeks of replay). The docs say so themselves. Quote them as smoke tests, not benchmarks.

---

## Watch out: summary

Ordered by how much they matter for a rebuild or an interview.

1. **Alert template path may fail to write its row** (`fabric/ai/nb_ai_explain_anomaly.Notebook/notebook-content.py#L127-L131`). All-null `model` with no schema (likely, untested). Run it once as a service principal.
2. **Empty open-order set** crashes the delivery scorer (`nb_ml_delivery_score#L90`). Verify on a quiet day.
3. **"One Spark session" claim** in the orchestrator (`nb_gold_load_scoring#L14`) may not match `notebookutils.notebook.run`. Verify in the monitoring hub.
4. **Reorder Poisson branch is unreachable** (`nb_ml_reorder_run#L183-L188`), but the docs describe it (`docs/model-cards/reorder.md#L12`). The algebra says it never runs.
5. **Reorder service level chosen and reported on the same hold-out** (`nb_ml_reorder_run#L260-L262`). Optimistic. Silent fallback to 0.80 (`#L262`).
6. **Unused ratio features** in demand features (`nb_ml_demand_features#L158-L162`), with a comment that describes a model that is not used (`#L159`).
7. **Override duplicates resolved differently** in demand score (`nb_ml_demand_score#L64`, no order) and reorder (`nb_ml_reorder_run#L308-L309`, newest wins).
8. **Model change does not re-run enrichment or embedding** (`nb_ai_review_enrich#L52-L56`, `nb_ai_review_embed#L69-L71`). The anti-join keys ignore the model name.
9. **Delivery models are registered without a gate** (`nb_ml_delivery_train#L172-L194`), unlike the demand champion (`nb_ml_demand_train#L165-L171`).
10. **Single-class fold can crash training** (`nb_ml_delivery_train#L153-L171`), after earlier folds have run. (inferred, sklearn behaviour)
11. **Null `is_on_time` counted as late** in the carrier table (`nb_ml_carrier_rank#L100`), if such rows exist. Verify.
12. **Data agent selects location detail** (`postal_code`, `city`, `lat`, `lon`) and **return rate mixes units and lines** (`stage_config.json#L3`). Both are judgment calls for the product owner.
13. **Stale and misleading comments.** `nb_ai_review_embed#L20` names a file that is not in the snapshot (`tests/ai/search_queries.yml`). `docs/ai/architecture.md#L57` says the alert is not built, but `docs/ai/alert.md#L3` says it is built.
14. **Hard-coded IDs.** The data agent source and the AI parameter file hold Dev IDs, against the rule in `SPEC.md#L119`. The data pipeline's `parameter.yml` is not in the snapshot.
15. **Timeouts.** Six 1-hour steps with retries can exceed the 6-hour pipeline timeout (`nb_gold_load_scoring#L37`, `pl_ml_scoring` `#L9`).
16. **Scripts without statement timeouts** (`tests/ai/run_question_set.py#L59-L63`, `tests/ai/score_search.py#L49-L53`). A hung Livy statement hangs the script.

## Glossary (first use is marked in the text)

- **LightGBM.** A gradient-boosted tree model: many small decision trees, each correcting the last.
- **Feature.** An input column the model learns from.
- **Label or target.** The answer the model learns (late or not; units sold).
- **Leakage.** A feature that already contains the answer, so the model looks better than it is.
- **Backtest, rolling origin, expanding window.** Train on the past, test on the next block, then move the cut-off forward. The training set grows each time.
- **AUC.** Area under the ROC curve for a yes or no model. 1.0 is perfect, 0.5 is chance.
- **PR-AUC.** Area under the precision-recall curve. Better than AUC when the positives are rare.
- **Log loss, Brier score.** Measures of how far the predicted probabilities are from the truth. Lower is better.
- **MAPE, WAPE.** Mean absolute percentage error (average of error over actual, per row). WAPE is total absolute error over total actual. MAPE breaks on zero actuals, so it skips them.
- **Poisson, negative binomial.** Count distributions. Poisson has variance equal to its mean. Negative binomial allows variance above the mean.
- **SHAP.** Each feature's share of one prediction. "TreeSHAP" is the exact version for tree models.
- **Shrinkage.** Pulling a small-sample estimate towards an overall average, so a few lucky cases do not dominate.
- **(s, S) policy.** Reorder when stock falls to `s`, order up to `S`.
- **Service level.** Probability of not running out during the lead time.
- **Lead time.** Days from order to arrival.
- **Embedding.** A list of numbers that represents the meaning of a text.
- **Cosine similarity.** How closely two embeddings point the same way. 1 is identical direction.
- **hit@k, MRR.** Share of queries with a correct result in the top k. Mean reciprocal rank: average of 1 over the rank of the first correct result.
- **Data agent.** A Fabric feature that answers questions by writing SQL over selected tables.
- **Activator.** Fabric's rules engine that triggers actions (email, notebook) on data conditions.
- **Idempotent.** Running it twice gives the same result.
- **Overwrite, MERGE.** Replace the whole table, or update matching rows and insert the rest.

## Rebuild notes (for later)

- Order to rebuild: features, train, score for each model; then the reorder simulation and recommendation; then carrier; then the orchestrator; then the AI layer. The orchestrator needs the outputs to exist, and the reorder needs the demand forecast.
- Keep the leakage rules from the delivery features header (`nb_ml_delivery_features#L15-L17`) next to any new feature.
- The shared failure-log and Gold-fallback blocks are copy-pasted across notebooks. A rebuild could move them into one module, but in Fabric notebooks that needs a shared library (inferred). Keep copies in step, or the guard will drift.
