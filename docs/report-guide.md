# Report guide (owner: BI)

Semantic model `sm_shoppulse`: Direct Lake on the Gold lakehouse of the same environment (`fabric/bi/parameter.yml`, #71). Measures live in the `_Measures` table, grouped in display folders. Values are checked against SQL on Gold by `tests/dax/test_kpis.py` (#72).

## Rules

- **OTIF, on-time and in-full** count only orders where the flag is known: an order not yet delivered has no on-time value; an order without warehouse SHIP events has no in-full value (see #40).
- **Dates:** each fact filters by its own date: order date (sales), purchase date (delivery), return date (returns), review date (reviews), snapshot date (stock). `Delivery` also has inactive relationships for promised and delivered date (use `USERELATIONSHIP`).
- **Stock** is a balance: `Stock On Hand` takes the last end-of-day balance per warehouse and product on or before the last selected date (Gold keeps rows only on days with a movement, #56).
- **Customers** are people (`customer_pseudo_id`), not Olist customer ids; customer and product attributes are the version valid at purchase (SCD2).
- **No free text** in the model: reviews carry score, LLM sentiment and topic only.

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
