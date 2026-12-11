# Phase 8 in plain words: late orders, incoming demand, reorders

Based on the Test data (a replay of about 7 weeks of orders, September to mid October 2026). Numbers are real for that data, but it is short, so treat them as a first look. Details and caveats are in the model cards in `docs/model-cards/`.

## Why orders are late

About 1 in 17 delivered orders arrives late (652 of 11,305, 5.8%).

- **The wait before the parcel leaves is the main driver.** Late orders waited 6.5 days to be handed to the carrier; on-time orders waited 2.6 days. When a parcel leaves on day 0 or 1, about 3% are late. When it waits 10 days or more, 28% are late.
- **After handover, late parcels also travel longer:** 14.6 days against 5.6.
- **A short promise is riskier.** Late orders had a promised window of 13 days on average; on-time orders had 18. In the current open orders, a short promise is the top warning sign for 12 of the 15 high-risk ones.
- **Carrier and warehouse do not explain it.** Late shares are 5.5 to 6.1% across carriers and 5.6 to 6.1% across warehouses. Regions range from 4.1 to 7.3%, with small samples at the extremes.

What the prediction can do: once a parcel is handed over, the model ranks risk well (it picks the late ones about 82 times out of 100 in a fair pairing test). At the moment of purchase it is only a rough signal (about 70). Of the 166 open orders it scored, 15 are high risk and 34 medium; the list is in `gold.pred_delivery_delay`. The practical lever is to ship faster: start with high-risk orders that have not left the warehouse.

## How many orders are coming

For the 28 days after the last data day (10 October to 6 November in the test data) the forecast is about **8,070 units, roughly 290 a day or 2,000 a week**. The largest categories are health and beauty (about 880 units), bed, bath and table (730), housewares (710), sports and leisure (520) and furniture and decor (510).

How far to trust it: the 20% error target is **not reached**. The forecast is the average of the last 28 days, because a trained model did not beat that average on this short history. For the daily total over all categories it is off by about 29% on average; for a single category in a single warehouse over one week it is off by about 64%, because each of those series sells only a few units a day. Use the totals and the biggest categories; do not plan on a single small series. With the full 2016 to 2018 history loaded, the model is retrained and the check is repeated; it takes over only if it wins.

If planners enter a weekly override in the write-back app, it replaces the forecast for that category, warehouse and week (spread evenly over the 7 days).

## What to reorder

Of 48,409 warehouse and product combinations, **697 need an order now, 849 units in total**: 264 products in HAM (327 units), 247 in DOR (302 units) and 186 in MUC (220 units). The list with quantities is in `gold.rec_reorder`.

How it was checked: replaying the last 3 weeks of real demand, the recommended levels left about 10% fewer units unavailable than the current rule (reorder at 1 or less, order up to 6), with the same stock on hand. The gain is small and the recommendation needs a very high service level to get it, so use it as a prioritised list rather than a promise. It assumes a 2-day delivery time from the supplier, which is a guess until real lead times are in the data. Levels set in the reorder policy app override the calculated ones.

## Carrier choice

Not part of the three questions, but worth one line: the carrier table ranks carriers per Bundesland, and on held-out orders its picks were late slightly less often (2.4% against 3.0%). In this simulated data carriers are assigned at random, so this is probably chance. There is no price data, so cost is not in the ranking.

## What would improve all of this

1. The full order history in Gold. The forecast and the reorder levels need months, not weeks.
2. Real supplier lead times and a carrier price list.
3. A check that the write-back category names match the product categories (`wb_forecast_override.category_code` against `category_en`).
