# Card: carrier recommendation (`gold.rec_carrier`, issue #94)

This is a ranking table, not a model. No MLflow run, no registered model, no training. Notebook `nb_ml_carrier_rank`, output `lh_ml.rec_carrier`, policy version `carrier_rank/1`.

## What it does

For each Bundesland (`dim_geography.region_code`) and carrier, it counts delivered parcels and measures the share that arrived late and the average days late. Small cells are pulled towards that carrier's overall value (20 pseudo parcels), so a carrier with 5 lucky parcels in a region does not win. The score is expected days late times a cost factor; the best score in a region gets rank 1 and `is_recommended = true`. `current_share` is today's share of the region's parcels.

## Cost: assumed equal

There is no carrier price list in the data, so `cost_eur_per_parcel` is null and every carrier has cost factor 1. The ranking is by expected delay alone. When a price list exists, fill `COST_FACTOR` in the notebook (relative cost per carrier) and the score becomes delay times cost.

## Data

Delivered orders in the bulk of the Test Gold replay window, purchased at least 30 days before the last delivery (same rows as the late-delivery model). 48 region × carrier cells over 16 regions; 42 have at least 30 parcels.

## Check on hold-out data

Ranked on the first 70% of orders (purchases to 2026-09-26) and judged on the last 30% (3,292 orders, all 16 regions): the carrier recommended for each region against the actual mix there.

| | Late rate | Average days late per parcel |
|---|---|---|
| Actual mix | 2.98% | 0.107 |
| Recommended carriers | 2.36% | 0.058 |

Fitted on the whole window, the expected days late per parcel is 0.277 for today's mix and 0.167 with every region on its rank-1 carrier.

## Limits, read before using

- **The simulated data has no real carrier effect.** The replay assigns carriers by hashing the order ID (Phase 8 EDA), so differences between carriers are mostly chance. The hold-out gain is about 20 fewer late parcels out of 3,292 and is not statistically solid; do not expect it to repeat. Treat the ranking as descriptive until real carrier data exists.
- No cost source; cost assumed equal.
- Carrier capacity, service type and parcel size are not considered.
- Cells with few parcels are shrunk but still noisy.

## Refresh

Run `nb_ml_carrier_rank` after each Gold load; it overwrites the table. Re-check the hold-out numbers when the full history is loaded.
