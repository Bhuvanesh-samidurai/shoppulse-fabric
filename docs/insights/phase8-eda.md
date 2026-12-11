# Phase 8 EDA: what Gold can and cannot support (issue #88)

## Bottom line

- **Late-delivery model:** worth building. Handling time and the promised window separate late from on-time orders.
- **Demand forecast:** the 20% MAPE target is not reachable on the data now in Gold.
- **Carrier recommendation:** the simulated data has no carrier effect and no cost, so "better than the current mix" cannot be shown honestly.
- **Reorder:** possible as a simulation, but lead times are not in Gold.

## Data used

`shoppulse-data-test`, `lh_gold`, read through the SQL endpoint on 2026-12-08 as `sp-agent-ds`. Dev Gold is not visible to this identity, and `shoppulse-feat-ds` has no Gold data. No Spark session was started. Reproduce with `python docs/insights/phase8/eda.py infra/secrets/sp-agent-ds.env`.

| Table | Rows | Range |
|---|---|---|
| fact_order_line | 12,995 | 2026-03-20 to 2026-10-19 (bulk: late Aug to mid Oct) |
| fact_delivery | 11,647 (11,305 delivered) | same orders |
| fact_stock_snapshot | 67,149 | 2026-09-01 to 2026-11-15 |

Test holds a replay window, not the full history. Orders before the window are the ones still open when it started, so July and earlier are almost all late. The last weeks contain only fast deliveries, so October looks better than it is. Training must drop both edges.

## Delivery delay

5.8% of delivered orders are late (652 of 11,305). Late orders took 6.5 days to hand over (on time: 2.6), 14.6 days in transit (5.6) and had a shorter promise (13.2 days against 18.1).

![by handling](phase8/late_by_handling_days.svg)

Late share rises from about 3% (handover on day 0 or 1) to 28% (10 days or more).

![by carrier](phase8/late_by_carrier.svg)
![by warehouse](phase8/late_by_warehouse.svg)
![by region](phase8/late_by_region.svg)
![by month](phase8/late_by_month.svg)

Carrier (5.5 to 6.1%) and warehouse (5.6 to 6.1%) barely differ. Regions range from 4.1 to 7.3%, with small samples at the extremes. Season cannot be assessed: there is no Black Friday or Q4 data.

## Demand

![by week](phase8/lines_by_week.svg)
![by category](phase8/lines_by_category.svg)

- 187 category × warehouse series; the average has 69 lines in total and the largest 537, over roughly 7 weeks of real volume.
- A 28-day horizon with 3 time folds needs far more history than that.
- Weekdays average 271 lines, weekends 208. There is one holiday (3 October), so holiday effects cannot be learned.

## Stock and lead time

- 48,409 warehouse × product pairs; on-hand 0 to 11, average 4.6.
- Stock is simulated by `generator/stock.py`: reorder when on-hand is 1 or less, up to 6, lead time 1 to 3 days, with emergency receipts so stock never goes negative.
- The baseline for `rec_reorder` therefore has no real stock-outs. The comparison must replay demand in an offline simulation without emergency receipts.
- Gold has receipts but not when they were ordered, so lead time cannot be measured.

## Why the carrier recommendation is weak

`generator/replay.py` assigns the carrier by hashing the order ID, with weights per macro region. Delivery dates come from the original marketplace orders. Carrier therefore cannot cause delay, and any difference between carriers is noise. No table holds carrier cost. 42 of 59 carrier × Bundesland cells have at least 30 deliveries.

## Candidate features

| Model | At purchase | Added at handover |
|---|---|---|
| Delay | promised days, warehouse, Bundesland, seller-to-customer distance, items, weight, volume, category, freight, order value, weekday, hour, holiday and peak flags, open orders at the warehouse | handling days, pick-to-ship hours, carrier |
| Demand | lags 7/14/28, rolling means, weekday, month, holiday, Black Friday week, Q4 flag, category, warehouse | |
| Reorder | forecast by product share, forecast error, on-hand, lead time, `wb_reorder_policy` | |
| Carrier | late rate and transit days per carrier × Bundesland, shrunk to the carrier average | |

Excluded as leakage: `delay_reason` (set only on late parcels), `delivered_ts`, `delivery_days`, `delivery_status`, review data.

All delay features can be derived from existing Gold tables.

## Requests to the Manager

1. **Load the full order history into Gold** (all of 2016 to 2018 as relocated, not a replay window). Without it the demand target should be dropped or restated, for example weekly and by category only.
2. **Carrier effect and cost** (DE1, DE2): either simulate a documented carrier effect and a price list, or restate `rec_carrier` as descriptive.
3. **Lead time** (DE2): expose reorder date or lead time, or accept 1 to 3 days as a stated assumption.
4. **Forecast override key** (DE2): `wb_forecast_override.category_code` must map to `dim_product.category_en`; confirm the values.
5. **`lh_ml` and DDL** (DE2): create `lh_ml`, add the shortcuts into Gold and regenerate `nb_ddl_40_gold` from the four contracts.

## Contracts

`contracts/gold/pred_delivery_delay.yml`, `pred_demand_forecast.yml`, `rec_reorder.yml`, `rec_carrier.yml`. All live in `lh_ml`.
