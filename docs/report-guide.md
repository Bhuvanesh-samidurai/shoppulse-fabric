# Report guide (owner: BI)

Semantic model `sm_shoppulse`: Direct Lake on the Gold lakehouse of the same environment (`fabric/bi/parameter.yml`, #71). Measures live in the `_Measures` table, grouped in display folders. Values are checked against SQL on Gold by `tests/dax/test_kpis.py` (#72).

## Rules

- **OTIF, on-time and in-full** count only orders where the flag is known: an order not yet delivered has no on-time value; an order without warehouse SHIP events has no in-full value (see #40).
- **Dates:** each fact filters by its own date: order date (sales), purchase date (delivery), return date (returns), review date (reviews), snapshot date (stock). `Delivery` also has inactive relationships for promised and delivered date (use `USERELATIONSHIP`).
- **Stock** is a balance: `Stock On Hand` takes the last end-of-day balance per warehouse and product on or before the last selected date (Gold keeps rows only on days with a movement, #56).
- **Customers** are people (`customer_pseudo_id`), not Olist customer ids; customer and product attributes are the version valid at purchase (SCD2).
- **No free text** in the model: reviews carry score, LLM sentiment and topic only.

## Security (#73)

- **Row-level security:** one static role per Bundesland, `Region <code>` (16), filtering `Customer[Region Code]`. Every fact with a customer follows: order lines, payments, deliveries, returns and reviews.
- **`All regions`:** headquarters, no filter. Workspace admins and members bypass roles.
- **Stock Snapshot isn't filtered.** It has no customer: stock belongs to the warehouses, so a regional manager sees total warehouse stock.
- **No object-level security needed:** Gold holds no personal columns (contract test). The pseudonym column `Customer Pseudo ID` is hidden, and the `Customers` measure counts it.
- **Membership:** Bhuvanesh assigns members in the Power BI service (Semantic model → Security); agents never manage it.
- **Data access:** the model reads Gold with the viewer's identity (Direct Lake SSO), so report viewers also need read on `lh_gold` of that environment.
- **Verified 2026-12-04:** "View as" `Region BY` gives GMV €608.52 (= SQL), Bundesländer visible: BY only. `All regions` gives the full totals.

## KPIs

| Folder | Measure | Definition | Format |
|---|---|---|---|
| Sales | GMV Gross | Gross merchandise value incl. 19%/7% VAT, EUR (order date) | `€#,0.00` |
| Sales | GMV Net | Merchandise value excl. VAT, EUR (order date) | `€#,0.00` |
| Sales | VAT Amount | VAT on order lines, EUR | `€#,0.00` |
| Sales | Freight | Freight charged on order lines, EUR | `€#,0.00` |
| Sales | Orders | Distinct orders with at least one line | `#,0` |
| Sales | Order Lines | Order items (one unit each in this data) | `#,0` |
| Sales | Avg Order Value | GMV Gross per order | `€#,0.00` |
| Sales | Customers | Distinct people (pseudonymised) who ordered | `#,0` |
| Sales | Payment Amount | Payments received, EUR | `€#,0.00` |
| Fulfilment | Orders Delivered | Orders with a delivery time (purchase date) | `#,0` |
| Fulfilment | On-Time % | Delivered before the end of the promised date, of orders whose on-time flag is known | `0.0%` |
| Fulfilment | In-Full % | All ordered items shipped, of orders whose in-full flag is known (needs warehouse SHIP events) | `0.0%` |
| Fulfilment | OTIF % | On time and in full, of orders where both flags are known | `0.0%` |
| Fulfilment | Late Delivery % | Delivered after the promised date, of orders whose on-time flag is known | `0.0%` |
| Fulfilment | Avg Delivery Days | Purchase to delivery, days | `#,0.0` |
| Fulfilment | Avg Pick-to-Ship Hours | First pick to handover to the carrier, hours | `#,0.0` |
| Fulfilment | Avg Days Late | For late orders: days between the promised date and delivery (carrier delay) | `#,0.0` |
| Returns | Returned Items | Items received back at a warehouse (return date) | `#,0` |
| Returns | Return Rate | Returned items per order line in the same period | `0.0%` |
| Returns | Refund Amount | Gross amount of returned lines, EUR | `€#,0.00` |
| Stock | Stock On Hand | Units on hand at the end of the selected period: last balance per warehouse and product on or before the last selected date | `#,0` |
| Stock | Avg Daily Issues 30d | Units picked per day over the 30 days up to the last stock movement in the selected period | `#,0.0` |
| Stock | Stock Coverage Days | Days the stock on hand lasts at the recent pick rate | `#,0.0` |
| Customer voice | Reviews | Customer reviews (review date) | `#,0` |
| Customer voice | Avg Review Score | Average star score, 1 to 5 | `0.00` |
| Customer voice | Avg Sentiment | Average LLM sentiment score, -1 (negative) to 1 (positive), reviews with text only | `0.00` |
| Customer voice | Negative Review % | Share of reviews with text labelled negative by the LLM | `0.0%` |

## Pages (v1, #74)

Executive overview · Fulfilment and warehouse · Carrier performance map · Customer voice. Forecast and write-back pages follow in Phases 8 and 9.

## Real-Time Dashboard (#75)

`rtd_shoppulse` on `kqldb_shoppulse` (Eventhouse `eh_shoppulse` in `shoppulse-data-<env>`). Generated by `python fabric/bi/tools/gen_rtd.py`; edit the generator, not the JSON.

- **Time range** parameter (default last 24 h) filters on `ingestion_time()`, because `event_ts` is replay time. Event-time charts bin on `event_ts`.
- Every tile first dedups with `summarize arg_max(ingestion_time(), *) by event_id`: a replayed window can reach KQL twice.
- Auto refresh 30 s.
- The data source in Git is the Dev KQL database; `fabric/bi/parameter.yml` swaps cluster URI and database id per environment. Feature workspaces read Dev KQL.
- Viewers need read on the KQL database of the same environment (`shoppulse-data-<env>`), not only on the BI workspace.

| Tile | Visual | Logic |
|---|---|---|
| Events in range | stat | distinct events, both streams |
| Events ingested, last 15 min | stat | `count_distinct(event_id)` with `ingestion_time() > ago(15m)`: is data flowing? |
| Late shipments | stat | `dcount(tracking_id)` with a `delay_reason` |
| Events per minute by stream | timechart | warehouse vs carrier, `bin(event_ts, 1m)` |
| Open picks per warehouse | column | latest of PICK/PACK/SHIP per order line is not SHIP |
| Carrier status funnel | bar | latest status per `tracking_id`, label → delivered |
| Late deliveries by reason and carrier | table | shipments and events per `delay_reason`, carrier |
| Event anomalies | timechart | `series_decompose_anomalies(events per minute, 2.5)`; `Anomaly` marks the flagged minutes |

Check (2026-12-05, Dev): Events in range 1,855 = `generator.e2e` KQL counts for the same window (wms 1,468 + carrier 387).
