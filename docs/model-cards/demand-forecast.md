# Model card: demand forecast (`gold.pred_demand_forecast`, issue #92)

## Purpose

Daily demand (units) per product category and warehouse for the next 28 days. It feeds `rec_reorder` (#93) and the planning views. Output: `lh_ml.pred_demand_forecast`, contract `contracts/gold/pred_demand_forecast.yml`.

## Result in one paragraph

**The 20% MAPE target is not met on the current data, and the LightGBM model does not beat a flat 28-day level.** Mean weekly MAPE per category and warehouse is 64% for the flat level, 68% for LightGBM and 76% for the seasonal-naive baseline. The scoring notebook therefore forecasts with the flat 28-day level (champion `flat28`) and keeps LightGBM as a challenger. The choice is re-made on every training run, so LightGBM takes over by itself once the full history is loaded and it wins the backtest. Accepted by Bhuvanesh: build on the current data and adjust when the full history arrives.

## Data

- Source: `gold.fact_order_line` (quantity), `dim_product.category_en`, `dim_warehouse`, `dim_date` (German holidays, Black Friday week, Q4), built into `lh_ml.ml_demand_features` by `nb_ml_demand_features`.
- Window: the bulk of the Test Gold replay, about 7 weeks (first and last partial days dropped), 187 category × warehouse series, 1.4 units per series per day on average. Quantity is 1 per line, so units equal lines.
- No Black Friday or Q4 days, and one German holiday (3 October): those effects cannot be learned yet.

## Method

- Direct multi-horizon (1 to 28 days). Features use only days up to the forecast origin: 7, 14 and 28-day means, category and warehouse level, same-weekday values at least one week back, weekday, holiday, Black Friday week, Q4, horizon, category and warehouse.
- LightGBM with Poisson loss. 10th and 90th percentiles come from a Poisson distribution around the forecast mean.
- Rolling-origin backtest, 3 folds, origins 28, 21 and 14 days before the last data day. A fold trains on rows whose target day is not after the origin and tests on the next days (28, 21 and 14 days; short folds because history is short). With the full history the offsets become 84, 56 and 28 days.
- Baselines: seasonal naive (same weekday of the last full week) and flat level (28-day mean).

## Metrics (MLflow experiment `shoppulse-demand-forecast-v2`, workspace `shoppulse-feat-ds`)

Run `3bec627f-015a-4098-b8b7-42c7711c50b9`, registered `demand_forecast/5`, champion `flat28`. Mean of 3 folds; weekly = 7-day totals per series, MAPE on buckets with demand.

| Forecast | MAPE weekly | WAPE weekly | MAPE daily | MAPE daily total |
|---|---|---|---|---|
| Flat 28-day level (champion) | 0.640 | 0.353 | 0.629 | 0.286 |
| LightGBM | 0.684 | 0.395 | 0.723 | 0.344 |
| Seasonal naive | 0.758 | 0.408 | 0.887 | 0.320 |

Fold weekly MAPE for the flat level: 0.605, 0.600, 0.715. The 80% interval covers 88.6% of actuals. Daily MAPE per series is not meaningful at 1.4 units a day; WAPE and the daily total across all series are the readable numbers (total daily MAPE 0.29).

Variants tried and dropped: LightGBM without category and warehouse identity (weekly MAPE 0.85), boosting on top of the flat level with trend ratios (0.91) and with calendar effects only (1.10). All were worse than the flat level because the replay window has a ramp-up and a fading tail that the model extrapolates.

## SHAP top features (LightGBM challenger, mean absolute SHAP)

`category_en` 1.16, `dow` 0.11, `cat_m28` 0.11, `warehouse_key` 0.09, `wh_m28` 0.06. The model mostly memorises category levels, which is why it does not beat the flat level on so little history.

## Write-back override rule

`bronze.wb_forecast_override` (mirror of `wb.forecast_override`) takes precedence over the model. A row gives a weekly quantity for `category_code` (matched to `category_en`), `warehouse_code` and `week_start` (Monday). The quantity is split evenly over the 7 days of the week: each day gets `override_qty = qty / 7` and `final_qty = override_qty`. Days without an override keep `final_qty = forecast_qty`. Only current rows count (`valid_to` in the future). A missing or empty override table works and leaves `override_qty` null. The scoring notebook checks the split on synthetic rows on every run. Not yet verified with live rows: whether `category_code` values equal `category_en` (open request to DE2 from the Phase 8 EDA).

## Limits

- About 7 weeks of history: no yearly seasonality, no Black Friday or Q4, no reliable weekday pattern.
- Per series the demand is a handful of units a day, so daily errors stay large however good the model is. Use weekly or category totals for decisions.
- Stock-outs are not in the data, so demand is observed sales, not true demand.

## Retraining

Run `nb_ml_demand_features`, `nb_ml_demand_train`, `nb_ml_demand_score` in that order, weekly. After the full 2016 to 2018 history is loaded, rerun: folds then use 84, 56 and 28 day offsets, the weekly MAPE can be compared with the 20% target again, and the champion switches to LightGBM only if it wins. Feature workspaces read Gold from `shoppulse-data-test` when their own `lh_gold` is empty; Dev, Test and Prod raise an error instead.
