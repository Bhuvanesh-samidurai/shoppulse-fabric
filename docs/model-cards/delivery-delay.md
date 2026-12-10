# Model card: late-delivery risk (`gold.pred_delivery_delay`, issue #91)

## Purpose

Estimate, for each order that is not yet delivered, the probability that it arrives after the promised date. Operations can sort open orders by risk and act early (prioritise picking, contact the customer). Output: `lh_ml.pred_delivery_delay`, one row per order, contract `contracts/gold/pred_delivery_delay.yml`.

Two LightGBM classifiers, one per scoring stage:

- `delivery_delay_purchase`: what is known when the order is placed. Used for orders not yet handed over.
- `delivery_delay_shipped`: the same plus handling hours, pick-to-ship hours and carrier. Used once the parcel is shipped.

## Data

- Source: Gold (`fact_delivery`, `fact_order_line`, `dim_product`, `dim_geography`, `dim_warehouse`, `dim_seller`, `dim_date`), built into `lh_ml.ml_delivery_features` by `nb_ml_delivery_features`.
- Trained on the Test Gold replay window read from `shoppulse-feat-ds`: 11,000 delivered orders, purchases 2026-09-05 to 2026-10-14.
- Excluded from training: orders before the bulk of the replay window (already open when it started, nearly all late) and orders in the last 30 days before the final delivery (late parcels not yet delivered would make them look on time).
- Never used as features: `delay_reason`, `delivered_ts`, `delivery_days`, `delivery_status`, review data. Seller history counts only orders delivered before the order was placed.

## Method and metrics

Expanding-window backtest on `purchase_ts`, 4 folds, never random. Final models train on all rows. Tracked in MLflow experiment `shoppulse-delivery-delay` (workspace `shoppulse-feat-ds`), registered as `delivery_delay_purchase/3` and `delivery_delay_shipped/3`.

| Stage | Run | Fold AUC (1 to 4) | Mean AUC | Mean PR-AUC | Target 0.75 |
|---|---|---|---|---|---|
| shipped | `9a6ae93e-8282-4126-8c9a-1b4fae1caf4c` | 0.698, 0.831, 0.834, 0.896 | **0.815** | 0.457 | met |
| purchase | `0ba88faa-1712-488f-ae6a-cb65218b0c0f` | 0.617, 0.663, 0.730, 0.787 | **0.699** | 0.121 | **not met** |

Each fold tests 2,200 orders. Test periods: 09-05 to 09-15, 09-15 to 09-22, 09-22 to 09-30, 09-30 to 10-14. Late share per fold: 3.5%, 10.5%, 5.8%, 2.3%.

Decision (Bhuvanesh, 2026-12-10): the 0.75 target applies to the shipped stage only; the purchase stage is accepted as a rough signal.

The purchase-stage model does not reach 0.75. The EDA (`docs/insights/phase8-eda.md`) found that lateness is driven by handling time, which is unknown at purchase; carrier and warehouse barely differ in the simulated data. The shipped-stage model meets the target because it sees handling time.

## SHAP top features

Mean absolute SHAP value (LightGBM exact TreeSHAP, in log-odds), top five.

- shipped: `promised_days` 0.90, `handling_hours` 0.45, `category_en` 0.33, `freight` 0.31, `pick_to_ship_hours` 0.30.
- purchase: `promised_days` 0.70, `category_en` 0.34, `wh_orders_48h` 0.23, `freight` 0.14, `seller_prior_n` 0.14.

`top_factor` in the output is the feature with the largest absolute SHAP contribution for that order.

## Risk bands

From out-of-fold scores: top 5% = `high`, next 15% = `medium`, the rest `low`. Thresholds stored per model in `meta.json`: purchase 0.058 / 0.206, shipped 0.031 / 0.152 (medium / high).

## Limits

- Only about 6 weeks of orders; the probabilities are not calibrated across periods (fold late share ranges from 2.3% to 10.5%). Use the band and rank, not the absolute value.
- The purchase-stage model is weak (AUC 0.70). Treat its bands as a rough signal.
- No Black Friday or Q4 history in the data; `is_peak` has no effect yet. `month` was removed because it only proxied time.
- Carrier is assigned by hashing in the simulation, so its effect is noise.
- Scoring covers open orders only (166 in the feature workspace run); delivered orders keep their last score.

## Retraining

Run `nb_ml_delivery_features`, `nb_ml_delivery_train`, `nb_ml_delivery_score` in that order, weekly or after a large Gold load. Retrain when mean backtest AUC of a shipped-stage run falls below 0.75, or when the full 2016 to 2018 history is loaded. Scoring picks the latest registered version. Only `shoppulse-feat-*` workspaces read Gold from `shoppulse-data-test` when their own `lh_gold` is empty; Dev, Test and Prod raise an error instead.
