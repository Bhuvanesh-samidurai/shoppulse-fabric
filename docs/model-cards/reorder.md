# Model card: reorder recommendations (`gold.rec_reorder`, issue #93)

## Purpose

For each warehouse × product, say when to reorder and how much: reorder point, safety stock, order-up-to level and a recommended quantity now. Output: `lh_ml.rec_reorder`, contract `contracts/gold/rec_reorder.yml`, policy version `reorder_policy/1`. Rule-based, so there is no registered model; the simulation run is tracked in MLflow experiment `shoppulse-reorder`.

## Method

- Demand rate per pair = category × warehouse forecast per day (`pred_demand_forecast.final_qty`, so write-back overrides flow in) × product share. Product share = the product's units over the history, shrunk with 0.5 pseudo units.
- Forecast error: dispersion φ = sum of squared errors / sum of forecasts of the 28-day-mean forecast on category × warehouse days (2.92 on the current data), scaled to the product by its share.
- Lead time: 2 days (mean of 1 to 3, variance 2/3). **This is an assumption** until Gold holds observed lead times; it matches the stock simulator in `generator/stock.py`.
- Reorder point = service-level quantile of lead-time demand (negative binomial; Poisson without extra variance). Safety stock = reorder point − expected lead-time demand. Order-up-to = reorder point + max(1, 7 days of demand).
- Recommended quantity = order-up-to − on-hand if on-hand ≤ reorder point, else 0.
- **`wb_reorder_policy` rule:** a current row (`valid_to` in the future) for the warehouse code and `material_id` = `product_id` replaces reorder point, safety stock and max stock; `policy_source = 'wb_reorder_policy'` and the quantity is computed from those levels. With no row or an empty table the model levels are used (`policy_source = 'model'`).

## Simulation against the baseline

The baseline is the current policy in the stock simulator: reorder when on-hand ≤ 1, order up to 6, lead time 1 to 3 days. Replay of the last 21 days of real demand (2026-09-19 to 2026-10-09), 45,848 warehouse × product pairs with a balance at the start, recommended levels computed only from data before the hold-out, no emergency receipts (unmet demand is lost), same random lead times for both policies, mean of 10 lead-time draws. Run `2c19ad6a-bd21-430c-abce-e94cb86df1f5` (workspace `shoppulse-feat-ds`, experiment `shoppulse-reorder`).

| Policy | Units short | Fill rate | Stock-out pair-days | Avg on-hand per pair |
|---|---|---|---|---|
| Baseline (s=1, S=6) | 54.4 | 98.2% | 23.8 | 4.593 |
| Recommended, service level 0.9999 | 48.7 | 98.4% | 20.4 | 4.597 |

3,052 units were demanded. The recommendation has fewer units short in 8 of the 10 draws (10% fewer on average) at the same average stock (+0.1%). The service level is the highest of the grid 0.80 to 0.9999 whose average stock stays within 1% of the baseline's. Lower levels are worse than the baseline: 0.99 gives 82 units short, 0.999 gives 63.

**Read this with care.** The gain is small and rests on 3,052 demanded units, a 3-week hold-out and a baseline that is already decent (98% fill). A service level of 0.9999 is extreme; it is what demand of a few units a month per pair needs to avoid lost sales. Average stock hardly differs between policies because most stock sits in pairs that never sell in the window; neither policy removes stock.

## Limits

- Lead time 2 days is an assumption; with a longer real lead time the reorder points are too low.
- Demand per product is derived from the category forecast; products with no sales get a tiny rate and a reorder point of 0 (order when out of stock).
- The category forecast is the flat 28-day level (see `demand-forecast.md`), so the recommendation moves with recent volume, which in this replay data fades at the end.
- Overrides from `wb_reorder_policy` were not exercised on live rows (the table is empty in the feature workspace).
- Stock-outs are not in the data, so past demand is observed sales.

## Retraining and refresh

Run `nb_ml_demand_*` first, then `nb_ml_reorder_run` (simulation and `rec_reorder` in one run), daily or after each Gold load. After the full history is loaded, rerun: the hold-out, φ and the chosen service level are recomputed, and the result can be compared with the numbers above.
