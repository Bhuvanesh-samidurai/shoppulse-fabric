# Part C: semantic model, reports, real-time dashboard and Fabric App

Code walkthrough for the BI part of ShopPulse. For the big picture read [../01-architecture.md](../01-architecture.md) first. This file goes into the files.

## 0. Scope and how to read this

- **Source:** git snapshot `6d52c45` (merge of PR #173, `bi/172-report-app-look`). Files were read from that commit with `git show` and `git grep`. The working tree is on another branch and was not used.
- **Covered:** `fabric/bi/` (semantic model, two reports, real-time dashboard, tools, Fabric App source, `parameter.yml`), `tests/dax/`, and `docs/report-guide.md` as a source.
- **Not covered in depth:** `fixtures.json` and lockfiles (skipped as asked). Presentation-only React files (`hero.tsx`, `charts.tsx`, `ui.tsx` internals, `MapScene.tsx`, `WarehouseScene.tsx`, `Robot.tsx`, `styles.css`) are described by role, not line by line. The generated `RealTimeDashboard.json` and the PBIR `visual.json` files are described through the generators that write them.
- **Secrets:** no `infra/secrets` file and no `.env*` file was read. `packages/frontend/.env.example` was opened once; it holds empty placeholders only. No Fabric, Azure or gh call was made. Tenant, workspace and item IDs are not copied here; the file and line are given instead.
- **Reference format:** `path#Lx-Ly`. Paths in this file are repo-relative. Where a file name has spaces (for example `Delivery Risk.tmdl`) the path is shown in backticks.
- **Reasons are labelled:**
  - **(stated)** = the reason is written in a code comment, README, `docs/`, `SPEC.md` or a generator docstring.
  - **(inferred)** = my own reasoning from the code. Treat it as a hypothesis until someone checks it.
  - **(observed)** = a plain fact I checked in the files (a count, a name, a relationship).
- **Watch out** = a possible bug, an untested path, or a doc that disagrees with the code. All of them are collected in section 9.

---

## 1. What is in part C and how it connects

```
sm_shoppulse (Direct Lake semantic model, RLS, 88 measures)
   |-- rpt_shoppulse      v1 report, written by tools/gen_report.py          (generator drifted, see 3.2)
   |-- rpt_shoppulse_v2   v2 report, written by tools/build_report_v2.py     (reads v1 files, see 3.3)
   '-- (DirectLake source) lh_gold in the same environment, swapped by parameter.yml

rtd_shoppulse (Real-Time Dashboard, KQL on kqldb_shoppulse)  <- tools/gen_rtd.py, parameter.yml

Fabric App (fabric/bi/app)
   fixtures.json  <- tools/export_fixtures.py reads lh_gold SQL endpoint (snapshot, not live)
   browser UI     -> rules in data/*.ts, screens, "Ask ShopPulse" (keyword rules)
   write-back     -> lib/auth.ts (MSAL sign-in) -> data/udf.ts -> udf_writeback (not proven yet)

tests/dax  -> queries the deployed model over XMLA and compares to SQL on Gold
```

Connections in one line each:
- The semantic model reads Gold with Direct Lake. Reports bind to the model by path (`rpt_shoppulse.Report/definition.pbir#L1-L9`, `rpt_shoppulse_v2.Report/definition.pbir`), so no connection string lives in a report.
- The real-time dashboard reads Eventhouse KQL, not the semantic model.
- The Fabric App does not query the model. It runs on a snapshot (`fixtures.json`). Its only live path is write-back.

---

## 2. Semantic model: `fabric/bi/sm_shoppulse.SemanticModel`

### 2.1 Files

| Path | Purpose | Key lines |
|---|---|---|
| `definition.pbism` | Item format 4.2, Q&A switched on | `definition.pbism#L1-L7` |
| `definition/database.tmdl` | Database name `sm_shoppulse`, compatibility level 1702 | `database.tmdl#L1-L2` |
| `definition/model.tmdl` | Culture en-US. `discourageImplicitMeasures` is on. Lists every table and role with `ref` lines | `model.tmdl#L1-L43` |
| `definition/expressions.tmdl` | One shared Direct Lake source, `DirectLake - Gold`, a OneLake URL to the Gold lakehouse | `expressions.tmdl#L1-L6` |
| `definition/relationships.tmdl` | 33 relationships (observed) | `relationships.tmdl#L1-L133` |
| `definition/roles/*.tmdl` | 17 roles: `All regions` plus 16 Bundesland roles | section 2.4 |
| `definition/tables/*.tmdl` | 20 tables: 18 Direct Lake tables, `_Measures`, `Trend Metric` | sections 2.2 and 2.5 |

**Why it is built this way**
- Direct Lake, one expression for all tables (stated): `expressions.tmdl#L1` says the source is the Gold lakehouse of `shoppulse-data-dev`, and that `fabric/bi/parameter.yml` swaps it per environment. Every table partition points at the same expression name (for example `Carrier.tmdl#L35-L40`).
- `discourageImplicitMeasures` (observed) means a user cannot drag a numeric column into a visual and get an automatic `SUM`. Every number a report shows must be a measure. This is inferred to be deliberate, because the report guide wants measures in one place (stated: `docs/report-guide.md#L3`).

### 2.2 Tables

Each Gold table is a Direct Lake entity. Column names follow Gold (`snake_case`) and are renamed to readable names with `sourceColumn`. Keys are hidden. Partition lines are the entity binding.

| Table (file) | Gold entity | What a row is | Partition line |
|---|---|---|---|
| `Carrier` (`Carrier.tmdl`) | `dim_carrier` | one carrier. Key `-1` = unknown member (stated: `Carrier.tmdl#L3`) | `#L35-L40` |
| `Customer` (`Customer.tmdl`) | `dim_customer` | one version of a customer (SCD2). Holds `Region Code`, the RLS column (stated: `Customer.tmdl#L25`) | `#L78-L83` |
| `Date` (`Date.tmdl`) | `dim_date` | one calendar day. `Date` is the key. Marked as a Time table (`#L2`) | `#L102-L107` |
| `Geography` (`Geography.tmdl`) | `dim_geography` | postcode-grain place. `Region Code` is not unique here (stated in `Carrier Recommendation.tmdl#L1`) | `#L67-L72` |
| `Product` (`Product.tmdl`) | `dim_product` | one version of a product (SCD2). `Category EN` is the category used in the report | `#L86-L91` |
| `Seller` (`Seller.tmdl`) | `dim_seller` | one seller | `#L37-L42` |
| `Time` (`Time.tmdl`) | `dim_time` | one minute of the day (`Time Key` = hour*100+minute, stated `#L3`) | `#L43-L48` |
| `Warehouse` (`Warehouse.tmdl`) | `dim_warehouse` | one warehouse (three in the data, inferred from the codes hard-coded in `build_report_v2.py#L372`) | `#L42-L47` |
| `Delivery` (`Delivery.tmdl`) | `fact_delivery` | one order's delivery. Fills in as the order moves through picked, packed, shipped, delivered | `#L176-L181` |
| `Order Line` (`Order Line.tmdl`) | `fact_order_line` | one order item. `Quantity` is always 1 in this data (stated `#L79`) | `#L128-L133` |
| `Payment` (`Payment.tmdl`) | `fact_payment` | one payment of an order | `#L67-L72` |
| `Return` (`Return.tmdl`) | `fact_return` | one returned item event | `#L88-L93` |
| `Review` (`Review.tmdl`) | `fact_review` | one review. No free text is in the model (stated: `docs/report-guide.md#L11`) | `#L88-L93` |
| `Stock Snapshot` (`Stock Snapshot.tmdl`) | `fact_stock_snapshot` | one warehouse and product on a day that had a stock movement | `#L66-L71` |
| `Delivery Risk` (`Delivery Risk.tmdl`) | `pred_delivery_delay` | one late-risk score per order (DS owns it, stated `#L1`) | `#L67-L72` |
| `Demand Forecast` (`Demand Forecast.tmdl`) | `pred_demand_forecast` | one category, warehouse and day in the 28-day horizon (stated `#L1`) | `#L90-L95` |
| `Reorder Recommendation` (`Reorder Recommendation.tmdl`) | `rec_reorder` | one warehouse and product: order now or not (stated `#L1`) | `#L107-L112` |
| `Carrier Recommendation` (`Carrier Recommendation.tmdl`) | `rec_carrier` | one carrier in one Bundesland, with its expected late rate (stated `#L1`) | `#L92-L97` |
| `_Measures` (`_Measures.tmdl`) | none | holds all 88 measures. Its only column is `Dummy`, and its partition is `ROW("Dummy", BLANK())` | `#L747-L755` |
| `Trend Metric` (`Trend Metric.tmdl`) | none (calculated) | three choices for the trend switch: GMV net, Orders, Avg order. Not related to anything (stated `#L1`) | `#L16-L18` |

**Why these choices**
- Surrogate keys are `int64` with `-1` for unknown (stated in the table comments). Keys are hidden so users cannot drag them into a visual.
- The three DS tables (`Delivery Risk`, `Demand Forecast`, `Reorder Recommendation`, `Carrier Recommendation`) carry no customer. That is why the RLS logic in section 2.4 treats them differently (stated: `docs/report-guide.md#L103-L105`).
- Sort orders: `Date[Month Name]` sorts by `Month` (`Date.tmdl#L40`), `Date[Day Name]` by `Day Of Week` (`#L59`), `Trend Metric[Metric]` by `Order` (`Trend Metric.tmdl#L7`). Without these, the months would sort alphabetically.

**Watch out**
- `Geography.Region Code` is not unique, so `Carrier Recommendation` has no relationship to `Geography` (stated `Carrier Recommendation.tmdl#L1`). The measures join them with `TREATAS`. This works but is easy to break (inferred).
- Columns `Customer[Geography Key]`, `Seller[Geography Key]`, `Warehouse[Geography Key]` exist but have no relationship (observed). They are hidden, so they do no harm, but they look like missing relationships to anyone reading the model (inferred).

### 2.3 Relationships

Source: `relationships.tmdl`. The file has 33 relationships (observed). All are single-direction, many-to-one from the fact to the dimension, which is the default and the right direction for filters that flow from dimensions to facts. The only two kinds that need more explanation are the inactive ones and the one-to-one one.

| Group | Relationships | Lines |
|---|---|---|
| Delivery to dimensions | Customer, Warehouse, Carrier, Ship To Geography, Purchase Date (active) | `#L1-L19` |
| Delivery, other dates | Promised Date and Delivered Date to `Date`, both **inactive** | `#L21-L29` |
| Order Line | Order Date, Order Time, Customer, Product, Seller, Warehouse, Ship To Geography | `#L31-L57` |
| Payment, Return, Review | Payment to Date and Customer; Return to Date, Customer, Product, Warehouse; Review to Date, Customer, Warehouse | `#L59-L93` |
| Stock Snapshot | Date, Warehouse, Product | `#L95-L105` |
| Delivery Risk | to `Delivery` on `Delivery Key`, one row per order (one-to-one) | `#L107-L109` |
| DS tables | Demand Forecast to Date and Warehouse; Reorder Recommendation to Warehouse, Product, Date; Carrier Recommendation to Carrier | `#L111-L133` |

**Inactive relationships (observed + stated)**
- `Delivery Promised Date Key to Date` and `Delivery Delivered Date Key to Date` are `isActive: false` (`relationships.tmdl#L21-L29`).
- Stated: `docs/report-guide.md#L8` says to use `USERELATIONSHIP` for them.
- Observed: no measure and no visual in `fabric/bi` uses `USERELATIONSHIP`. The `Avg Days Late` measure reads the promised date key with arithmetic instead (`_Measures.tmdl#L83-L92`).
- Watch out: the documented rule has no code behind it. A user who wants "late by promised date" in a visual gets the purchase-date view unless they write their own measure.

**Relationships that do not exist (observed)**
- `Review` has no link to `Delivery`, `Carrier` or `Product`. Reviews are joined only to date, customer and warehouse. This matters for the Customer voice page (section 3.3, Watch out).

### 2.4 Row-level security (RLS)

Files: `roles/All regions.tmdl` and `roles/Region XX.tmdl` for the 16 codes BB, BE, BW, BY, HB, HE, HH, MV, NI, NW, RP, SH, SL, SN, ST, TH.

- `All regions` (`All regions.tmdl#L1-L3`): "Headquarters: every Bundesland". Only `modelPermission: read`, no table filter.
- Each `Region XX` role (example `Region BY.tmdl#L1-L7`):
  - `modelPermission: read`
  - `tablePermission Customer = [Region Code] = "BY"`
  - `tablePermission 'Carrier Recommendation' = [Region Code] = "BY"`

**How the filter reaches the facts (inferred from the relationships)**
- `Customer` is the one-side of the relationship to `Delivery`, `Order Line`, `Payment`, `Return` and `Review` (`relationships.tmdl#L1-L3`, `#L39-L41`, `#L59-L93`). A filter on `Customer` flows down to those facts. That is the whole RLS mechanism for sales, payments, deliveries, returns and reviews.
- `Delivery Risk` has no customer. It follows `Delivery` through its one-to-one relationship (`#L107-L109`), so it is filtered too (stated: `Delivery Risk.tmdl#L1`).
- `Carrier Recommendation` is filtered directly by its own `Region Code` (stated: `docs/report-guide.md#L104`).

**What is not filtered (stated in the guide, observed in the model)**
- `Stock Snapshot`, `Demand Forecast`, `Reorder Recommendation`: warehouse data with no customer (stated: `docs/report-guide.md#L17` and `#L105`).
- `Warehouse`, `Geography`, `Carrier`, `Product`, `Seller`, `Date`, `Time`: dimensions, no role filter.
- `Customers` and `Payment Amount` are filtered through `Customer`.

**Watch out (inferred, needs a test)**
- A regional manager sees `Actual Units` and `Actual Units Last 28 Days` filtered to their Bundesland (they come from `Order Line`), but `Forecast Units` is the whole warehouse plan. The card "Forecast vs Last 28 Days %" therefore compares a national forecast with regional sales. The guide explains that the forecast is not filtered (stated `docs/report-guide.md#L105`) but does not mention this comparison.
- Workspace Admin and Member roles bypass RLS (stated: `docs/report-guide.md#L16`). That is a Power BI rule, not something this repo can check.
- The role check that exists is `tests/dax/test_rls.py`, which covers only `Region BY` and `All regions` (section 8).

### 2.5 Measures (`_Measures.tmdl`, 88 measures)

Counts by folder (observed): Sales 9, Fulfilment 8, Returns 3, Stock 3, Customer voice 4, Late-delivery risk 6, Demand forecast 6, Recommendations 6 (= 45 base measures). Comparison 21 (one "month end" helper, 11 "vs Previous Month" texts, 9 "Change Colour" hidden colours). Report graphics 22 (9 Spark lines, 6 rings, `Trend Value`, 6 status counts, plus the rings and status are in the same folder). Total 88.

Every measure in this file is written in the same shape:

```
/// <description, stated>
measure 'Name' = <DAX>
    formatString: <format>
    displayFolder: <folder>
```

`///` lines are the stated meaning. Where a measure has an explicit reason in a comment (for example `#172` or "not a calibrated probability"), it is quoted. Otherwise the reason is inferred.

#### 2.5.1 Sales (9)

| Measure | DAX (short) | Why (stated unless marked) | Lines |
|---|---|---|---|
| GMV Gross | `SUM('Order Line'[Gross Amount])` | Gross merchandise value incl. VAT, order date | `#L3-L6` |
| GMV Net | `SUM('Order Line'[Net Amount])` | Excl. VAT | `#L8-L11` |
| VAT Amount | `SUM('Order Line'[VAT Amount])` | VAT on lines | `#L13-L16` |
| Freight | `SUM('Order Line'[Freight Amount])` | Freight charged on lines | `#L18-L21` |
| Orders | `DISTINCTCOUNT('Order Line'[Order ID])` | Distinct orders with at least one line. Uses the order id, not a row count | `#L23-L26` |
| Order Lines | `COUNTROWS('Order Line')` | Items. The comment says one unit each (stated) | `#L28-L31` |
| Avg Order Value | `DIVIDE([GMV Gross], [Orders])` | Gross per order. Built on two measures, so the filters match | `#L33-L36` |
| Customers | `COUNTROWS(SUMMARIZE('Order Line', Customer[Customer Pseudo ID]))` | Distinct pseudonymised people. The pseudo ID is hidden and only counted (stated `docs/report-guide.md#L18`) | `#L38-L41` |
| Payment Amount | `SUM(Payment[Amount])` | Payments received. Uses the payment table, so its date is the order date | `#L43-L46` |

#### 2.5.2 Fulfilment (8)

| Measure | DAX (short) | Why | Lines |
|---|---|---|---|
| Orders Delivered | `CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Delivered Time]))` | An order counts as delivered when it has a delivered time (stated: "purchase date") | `#L48-L51` |
| On-Time % | `DIVIDE(count where Is On Time = TRUE, count where Is On Time known)` | Denominator only counts orders whose flag is known (stated: an open order has no value) | `#L53-L56` |
| In-Full % | same pattern on `Is In Full` | Needs warehouse SHIP events (stated `#L58`) | `#L58-L61` |
| OTIF % | same pattern on `Is OTIF` | On time and in full. Only orders with both flags known (stated `#L63`) | `#L63-L66` |
| Late Delivery % | `DIVIDE(count Is On Time = FALSE, ...)` | Late share. Complement of On-Time %, same denominator | `#L68-L71` |
| Avg Delivery Days | `AVERAGE(Delivery[Delivery Days])` | Purchase to delivery | `#L73-L76` |
| Avg Pick-to-Ship Hours | `AVERAGE(Delivery[Pick To Ship Hours])` | First pick to carrier handover | `#L78-L81` |
| Avg Days Late | `AVERAGEX(FILTER(Delivery, Is On Time = FALSE), DATEDIFF(promised date, Delivered Time, DAY))` | Delay in days for late orders only. The promised date is read from `Promised Date Key` (yyyymmdd) with `DATE(INT(k/10000), MOD(INT(k/100),100), MOD(k,100))` | `#L83-L92` |

The rule "a flag not yet known is not counted" is in every percentage. It is stated in `docs/report-guide.md#L7` and in the descriptions.

#### 2.5.3 Returns (3)

| Measure | DAX | Why | Lines |
|---|---|---|---|
| Returned Items | `SUM('Return'[Quantity])` | Items received back, return date | `#L94-L97` |
| Return Rate | `DIVIDE([Returned Items], [Order Lines])` | Returned items per order line | `#L99-L102` |
| Refund Amount | `SUM('Return'[Refund Amount])` | Gross of the returned lines | `#L104-L107` |

**Watch out:** `Return Rate` divides returns by return date by order lines by order date. The guide says "in the same period" (stated `#L45`), but the two facts use different date axes. In a short period, returns of older orders raise the rate (inferred). The test `tests/dax/test_kpis.py` checks the same formula, so it does not catch this.

#### 2.5.4 Stock (3)

| Measure | DAX (summarised) | Why | Lines |
|---|---|---|---|
| Stock On Hand | Last balance per warehouse and product on or before the last selected date, summed | Stock is a balance. Gold has rows only on movement days (stated `docs/report-guide.md#L9`) | `#L109-L120` |
| Avg Daily Issues 30d | Issues over the 30 days ending on the last stock date, divided by 30 | Pick rate used for cover | `#L122-L129` |
| Stock Coverage Days | `DIVIDE([Stock On Hand], [Avg Daily Issues 30d])` | Days of cover | `#L131-L134` |

**Watch out:** `Avg Daily Issues 30d` always divides by 30. If the data has fewer than 30 days, the rate is too low (inferred).

#### 2.5.5 Customer voice (4)

| Measure | DAX | Why | Lines |
|---|---|---|---|
| Reviews | `COUNTROWS(Review)` | Reviews, review date | `#L136-L139` |
| Avg Review Score | `AVERAGE(Review[Score])` | Stars 1 to 5 | `#L141-L144` |
| Avg Sentiment | `AVERAGE(Review[Sentiment Score])` | LLM score, -1 to 1, reviews with text only (stated) | `#L146-L149` |
| Negative Review % | `DIVIDE(CALCULATE([Reviews], label = "negative"), CALCULATE([Reviews], label known))` | Share of labelled reviews that are negative | `#L151-L154` |

#### 2.5.6 Late-delivery risk (6)

These measures read `Delivery Risk` (DS scores). The guide says the score is a rough first look (stated `docs/report-guide.md#L109`).

| Measure | DAX (short) | Why | Lines |
|---|---|---|---|
| Open Orders Scored | `CALCULATE(COUNTROWS('Delivery Risk'), Delivery[Delivery Status] IN {open, picked, packed, shipped})` | "Open" means not yet delivered (stated `#L156`). The model keeps old scores of delivered orders, so the status filter is needed (stated `docs/report-guide.md#L78`) | `#L156-L159` |
| High-Risk Open Orders | `CALCULATE([Open Orders Scored], Risk Band = "high")` | Top 5 percent (stated `#L161`) | `#L161-L164` |
| Medium-Risk Open Orders | same with `"medium"` | Next 15 percent (stated `#L166`) | `#L166-L169` |
| Avg Late Probability | `CALCULATE(AVERAGE(Late Probability), status IN open list)` | Relative signal, not calibrated (stated `#L171`) | `#L171-L174` |
| Late Probability | `IF(HASONEVALUE(Delivery Key), AVERAGE(Late Probability))` | One order only. Blank for a group, so a table of orders shows the score and a card does not (stated `#L176`) | `#L176-L179` |
| Main Risk Factor | `SWITCH(SELECTEDVALUE(Top Factor), "promised_days", "Short promised delivery window", ..., SUBSTITUTE(f, "_", " "))` | Plain words for the top factor. Unknown factors fall back to the raw name with spaces | `#L181-L194` |

**Watch out:** the `SWITCH` covers seven factors. `RiskScreen.tsx` in the app claims to use "the same" list but adds three more (section 6). For those three, this measure shows raw text such as `dist wh km`.

#### 2.5.7 Demand forecast (6)

| Measure | DAX | Why | Lines |
|---|---|---|---|
| Forecast Units | `SUM('Demand Forecast'[Final Qty])` | Model forecast, planner override included (`Final Qty` = override if any, stated `Demand Forecast.tmdl#L59`) | `#L196-L199` |
| Model Forecast Units | `SUM('Demand Forecast'[Forecast Qty])` | Same without overrides | `#L201-L204` |
| Forecast Units Per Day | `DIVIDE([Forecast Units], DISTINCTCOUNT(Forecast Date Key))` | Average per day over the horizon | `#L206-L209` |
| Actual Units | `CALCULATE([Order Lines], TREATAS(categories in forecast, Product[Category EN]))` | Units sold per day for the forecast categories, so the two lines compare like with like (stated `docs/report-guide.md#L76`) | `#L211-L217` |
| Actual Units Last 28 Days | Last 28 days up to the last order day, ignoring the date slicer, for forecast categories | Fixed window to compare with the forecast's 28 days | `#L219-L227` |
| Forecast vs Last 28 Days % | `DIVIDE(Forecast Units - Actual Last 28, Actual Last 28)` | Change, format with sign | `#L229-L232` |

#### 2.5.8 Recommendations (6)

| Measure | DAX (short) | Why | Lines |
|---|---|---|---|
| Products To Reorder | `CALCULATE(COUNTROWS('Reorder Recommendation'), Recommended Qty > 0)` | Pairs with an order now | `#L234-L237` |
| Units To Order | `SUM(Recommended Qty)` | Total | `#L239-L242` |
| Recommended Carrier | `IF(HASONEVALUE(Region Code) && NOT ISBLANK(k), name of carrier with Carrier Key k)`, where `k = MAX(Carrier Key)` among rows with `Is Recommended` | One carrier name per Bundesland. Blank for more than one Bundesland (comment) | `#L244-L250` |
| Expected Late % Recommended | `AVERAGE(Expected Late Rate)` for the recommended row | The expected late share with the recommended carrier | `#L252-L258` |
| Expected Late % Current Mix | `SUMX(rate * current share) / SUM(current share)` | Late share with today's mix | `#L260-L266` |
| Parcels Observed | `SUM(Deliveries Observed)` | Sample size behind the ranking | `#L268-L274` |

**Watch out**
- `Recommended Carrier` takes `MAX(Carrier Key)` to pick one row. `Carrier Key` is a hash (stated `Carrier.tmdl#L3`), so the maximum is arbitrary. The measure works only if exactly one row per Bundesland is recommended (inferred).
- The guide says carriers are random in the simulated data and there is no price data (stated `docs/report-guide.md#L112`). So the recommendation is a placeholder, and the card should be read that way.

#### 2.5.9 Comparison with the previous month (21 measures, hidden helpers included)

- `Comparison Month End` (`#L276-L284`, hidden): the last day of the latest complete month with orders, inside the date slicer. It uses `CALCULATE(MAX(order date key), REMOVEFILTERS(), VALUES(Date[Date]))`, so only the date slicer is kept (stated: "#172").
- Template (one per measure, `#L286-L354`):

  ```
  VAR e = [Comparison Month End]
  VAR cur  = CALCULATE([<base>], DATESBETWEEN('Date'[Date], EOMONTH(e,-1)+1, e))
  VAR prev = CALCULATE([<base>], DATESBETWEEN('Date'[Date], EOMONTH(e,-2)+1, EOMONTH(e,-1)))
  RETURN IF(ISBLANK(e)||ISBLANK(cur)||ISBLANK(prev), "No previous month",
            "<Mon> vs <Mon>: " & IF(cur >= prev, "▲ ", "▼ ") & "<change>")
  ```

  The template is `build_report_v2.py#L122-L131`. The change is a percentage, except for `OTIF %` and `Return Rate`, which show points (`#L328-L354`, uses `* 100` and "pts").

- The 11 text measures and their base measures: `GMV Net vs Previous Month` (`#L286-L298`), `GMV Gross vs ...` (`#L300-L312`), `Orders vs ...` (`#L314-L326`), `OTIF % vs ...` (`#L328-L340`, points), `Return Rate vs ...` (`#L342-L354`, points), `Avg Pick-to-Ship Hours vs ...` (`#L569-L581`), `Avg Days Late vs ...` (`#L583-L595`), `Orders Delivered vs ...` (`#L597-L609`), `Reviews vs ...` (`#L611-L623`), `Avg Review Score vs ...` (`#L625-L637`), `Avg Sentiment vs ...` (`#L639-L651`).
- The 9 colour measures (hidden) return `#00785A` (green) or `#B34A00` (orange) from the arrow in the text (template: `build_report_v2.py#L162-L168`). The direction is set by `COMPARED` (`build_report_v2.py#L133-L135`): a rise is good for `Orders Delivered`, `Reviews`, `Avg Review Score`, `Avg Sentiment`; a rise is bad for `Avg Pick-to-Ship Hours` and `Avg Days Late`. Concretely: `Avg Days Late Change Colour` (`#L660-L665`) is orange when the text has "▲". That matches the intent.

**Watch out**
- `Avg Days Late vs Previous Month` and `Avg Pick-to-Ship Hours vs ...` show a percentage change, but the values are days and hours. A reader sees "▲ 12.0%" for days (inferred; presentation only).
- The colour measures search for an arrow character in the text. Renaming the text would break the colour silently (inferred).
- `GMV Net Change Colour` etc. are in the same folder as the text, so the colour and the text are always computed together (observed, fine).

#### 2.5.10 Report graphics (22)

These are not business numbers. They are SVG pictures and status counts, returned as `data:image/svg+xml` strings. Each is set with `dataCategory: ImageUrl` so a card or image can show it.

- **Spark lines (9, `#L356-L527` and the other spark blocks):** `Spark GMV Net`, `Spark GMV Gross`, `Spark Orders`, `Spark Avg Pick-to-Ship Hours`, `Spark Avg Days Late`, `Spark Orders Delivered`, `Spark Reviews`, `Spark Avg Review Score`, `Spark Avg Sentiment`. Template (`build_report_v2.py#L105-L114`): one value per month (`SUMMARIZE` on year and month), scaled to a 120 by 50 box, drawn as a `polyline`.
  - Why this way (stated: "small line (SVG) for the report cards"). Why not a native sparkline: a card cannot show one, so the picture is the only way to put a trend inside a card (inferred).
- **Rings (6):** `OTIF Ring` (`#L401`), `In-Full Ring` (`#L529`), `On-Time Ring` (`#L539`), `Negative Review Ring` (`#L549`), `Positive Review Ring` (`#L559`), `Late Probability Ring` (`#L730`). Template (`build_report_v2.py#L116-L120`): a grey circle with a coloured arc whose length is `p * 251.3`, and the percentage printed in the middle. The colour differs per ring: blue, green, orange, or amber for the late ring.
  - Deviations: `Late Probability Ring` shows one decimal (`build_report_v2.py#L157`). `Positive Review Ring` computes its share inline without a helper measure. Rings use `COALESCE(p,0)`, so a blank shows an empty ring with "–".
- **`Trend Value` (`#L411-L416`):** the chosen measure of the trend switch. `SWITCH(SELECTEDVALUE(Trend Metric[Metric], "GMV net"), "Orders", [Orders], "Avg order", [Avg Order Value], [GMV Net])`. The format changes with the choice (`formatStringDefinition`). Why: one line chart and one switch, not three charts (inferred from the v2 page design, `build_report_v2.py#L503-L505`).
- **Status counts (6, `#L695-L745`):** `Status Open`, `Status Picked`, `Status Packed`, `Status Shipped`, `Status Delivered`, `Status Not completed`. Each is `CALCULATE(COUNTA(Delivery[Order ID]), KEEPFILTERS(Delivery[Delivery Status] IN {…})) + 0`. The `KEEPFILTERS` keeps the user's filters, and `+ 0` turns a blank into 0 (inferred from the form).

#### 2.5.11 Measure coverage by automated tests

- `tests/dax/test_kpis.py` checks 28 distinct measures against SQL on Gold (30 cases, two of them are BY variants). See section 8.
- So 60 of 88 measures have no automated check (observed). Examples: `Avg Days Late`, `Late Delivery %`, `Main Risk Factor`, `Recommended Carrier`, every comparison, every ring, every spark, every status count.

### 2.6 Model watch-outs (collected)

1. Inactive `Promised` and `Delivered` date relationships have no measure that uses them (observed). The documented rule (stated) is not implemented.
2. `Review` has no relationship to product, carrier or delivery (observed). The Customer voice page's category and carrier slicers do not filter reviews (see 3.3).
3. Region RLS and forecast: regional managers compare regional actuals with a national forecast (inferred, see 2.4).
4. `Return Rate` mixes return date and order date (stated intent, inferred risk).
5. `Recommended Carrier` depends on a unique recommended row per Bundesland (inferred).
6. The DAX tests cover 28 of 88 measures and skip unless a workspace is set (section 8).

---

## 3. Reports (PBIR)

### 3.1 Folder structure of a PBIR report (what each file is)

Both reports use the same layout. The structure is written by Power BI tooling; the repo keeps the text files and nothing binary except images.

| Path (under `rpt_<name>.Report/`) | What it is | Example line |
|---|---|---|
| `.platform` | Fabric item metadata: display name, description, logical id | (written by the generator, `gen_report.py#L302-L305`) |
| `definition.pbir` | Points to the model by relative path. No connection string here | `definition.pbir` lines 4-8 (`"path": "../sm_shoppulse.SemanticModel"`) |
| `definition/version.json` | Report format version | generated by the tool |
| `definition/report.json` | Theme (base Fluent 2 plus `ShopPulse.json` or `ShopPulseApp.json`), resource packages, report settings | `report.json` `themeCollection` and `resourcePackages` |
| `definition/pages/pages.json` | Page order and active page | `pages.json#L3-L11` (v2) |
| `definition/pages/<pageId>/page.json` | One page: name, size 1280 by 720, background (v2 only) | `gen_report.py#L323-L324`, `build_report_v2.py#L645-L648` |
| `definition/pages/<pageId>/visuals/<visualId>/visual.json` | One visual: type, position, query bindings, format objects, filters, sync group | `gen_report.py#L80-L95`, `build_report_v2.py#L277-L307` |
| `definition/bookmarks/` (v2 only) | Nine files: `bookmarks.json` and eight open/closed filter bookmarks | `build_report_v2.py#L668-L684` |
| `StaticResources/RegisteredResources/` | The custom theme JSON, and in v2 eight PNG backgrounds and four drawer images | `gen_report.py#L314-L315`, `build_report_v2.py#L85-L101` |

**Key PBIR ideas (for an interview)**
- **Position:** every visual has `x, y, width, height, z, tabOrder` in pixels of a 1280 by 720 canvas.
- **Query state (`queryState`):** the bindings. Each well (`Values`, `Category`, `Y`, `Data`, `Rows`, ...) lists projections. A projection is either a column (`Column`), a measure (`Measure`), or an aggregation (`Aggregation`). `queryRef` is the name the visual uses internally; `nativeQueryRef` is the name in the model.
- **Visual container objects (`visualContainerObjects`):** title, subtitle, background, border, shadow, and `general.altText`. Every visual in this repo has a title and alt text (stated: `docs/report-guide.md#L59`).
- **Objects (`objects`):** formatting per visual (labels, axes, colours, data points, column widths).
- **Sort definition:** the default sort of a visual.
- **Filters (`filterConfig`):** visual-level filters. Used for "risk band is high or medium" and "reorder quantity above 0" (`gen_report.py#L60-L77`).
- **Sync group:** slicers with the same `syncGroup.groupName` share a selection across pages (stated: "Every page has the same synced filters", `docs/report-guide.md#L59`; implemented in `gen_report.py#L108-L123`).
- **Bookmarks:** saved states of a page. v2 uses two per page (open and closed filter drawer) to show and hide the drawer (section 3.3).

### 3.2 v1 report `rpt_shoppulse` (generated by `tools/gen_report.py`)

**What it is (stated):** the first report, #74 with the forecast page added in #97. The guide says to edit the generator, not the JSON (`docs/report-guide.md#L57`).

**How the generator works (`fabric/bi/tools/gen_report.py`)**
1. `main()` (`#L294-L332`): removes the old report folder if it has an id (`#L296-L298`), runs the PBIR CLI scaffold (`#L299-L300`), deletes the generated `.pbip` launcher (`#L301`), writes `.platform`, adds the custom theme (`#L307-L315`), writes each page and visual (`#L317-L326`), sets page order (`#L327-L330`), and validates the result (`#L331-L332`).
2. Helpers: `measure()` and `column()` build bindings (`#L36-L43`), `agg()` builds aggregations (`#L46-L50`), `container()` builds title and alt (`#L53-L57`), `in_filter()` and `gt_filter()` build the visual filters (`#L60-L77`), `visual()` writes one visual (`#L80-L95`), `slicers()` writes the three synced slicers (`#L108-L123`), `kpis()` writes a card row (`#L126-L128`), `textbox()` writes a note (`#L98-L105`).
3. `PALETTE` (`#L21`) is Okabe-Ito, a colour-blind-safe set. Stated: `docs/report-guide.md#L59`.
4. Ids are hashes of names (`hid()`, `#L24-L25`): stable across runs so a diff stays small (stated, `#L5`).

**Pages in the generator (`pages()` and `forecast_page()`)**

| Page (display name) | Visuals | Lines |
|---|---|---|
| Executive overview | Slicers. KPI card row (GMV Net, GMV Gross, Orders, OTIF %, Return Rate). Line GMV Net by day. Line Return Rate by day. Bar Top categories by GMV Net | `#L138-L149` |
| Fulfilment and warehouse | KPI row (Pick-to-ship, OTIF, In-Full, Stock On Hand, Stock Coverage Days). Column Orders by delivery status. Columns OTIF by warehouse. Bars Stock coverage and Pick-to-ship by warehouse | `#L151-L168` |
| Carrier performance | Azure map by Bundesland (size = Orders Delivered, tooltips On-Time % and Avg Days Late). Matrix On-Time % by state and carrier. Bars On-Time % and Avg Days Late by carrier | `#L170-L190` |
| Customer voice | KPI row (Reviews, Avg Review Score, Avg Sentiment, Negative Review %). Line Sentiment by day. Bar Reviews by topic. Column Score distribution. Donut Sentiment labels | `#L192-L205` |
| Forecast and risk (#97) | Only the warehouse slicer and a text box of data limits. (1) KPI row for open orders, a table of the high and medium risk open orders, and a bar by risk band. (2) KPI row for forecast, a line of actual against forecast, and a table by category and warehouse. (3) KPI row for reorder, a reorder table, a carrier map by Bundesland, and a carrier table | `#L211-L286` |

**Watch out: the generator and the committed v1 do not match (verified)**
- The generator writes **five** pages. The committed `pages.json` lists **six** page names: Executive overview, Fulfilment and warehouse, Carrier performance, Customer voice, Late delivery risk, and Demand and reorder (`rpt_shoppulse.Report/definition/pages/pages.json`).
- Checked by hashing: the id `c65757e985bac5155e8b` equals the hash of the name "Forecast and risk" (the generator name). But the committed display name for that id is "Late delivery risk". The id `d172a0000000000000a1` is not a hash of any generator name. So the committed v1 was edited after the generator ran, and it was split into two pages by hand.
- Consequence (inferred): running `gen_report.py` again deletes the committed 6-page report (`#L298`) and writes 5 pages. That breaks `build_report_v2.py`, which reads visuals from the v1 files (section 3.3).
- The report guide's "Pages (v1, #74)" table describes the generator, not the committed file (stated `docs/report-guide.md#L61-L68`).

### 3.3 v2 report `rpt_shoppulse_v2` (built by `tools/build_report_v2.py`)

**What it is (stated):** the new look from #172 (`build_report_v2.py#L1`). Six pages, with a background picture per page, a filter drawer, and cards that show the change against the month before.

**How the builder works (`fabric/bi/tools/build_report_v2.py`)**

Run order (`__main__`, `#L687-L694`):
1. Turn off the theme's page background (`#L688-L691`).
2. `model()` (`#L147-L201`): appends the missing measures to `_Measures.tmdl` and rewrites `Trend Metric.tmdl`. It only adds a measure whose name is not in the file yet (`#L174`). It also adds `ref table 'Trend Metric'` to `model.tmdl` (`#L198-L201`).
3. `report()` (`#L635-L664`): builds each page with its builder function, writes `page.json`, pages order, theme images list, deletes stale PNGs (`#L662-L664`), then writes bookmarks (`#L665`).

Building blocks:
- `background()` (`#L42-L64`): draws the page picture with Pillow. A gradient, white cards with shadows, a title and captions. The picture is a PNG in `StaticResources`.
- `drawer_image()` (`#L85-L101`): the dark side panel for the filters.
- `chrome()` (`#L369-L390`): the header pill slicer (warehouse or carrier), the "Filters" button, and the hidden drawer with its date, carrier, state and category slicers.
- `Page.add()` (`#L277-L308`): writes one visual, sets IDs as `172` + page prefix + counter, and marks drawer visuals hidden (`#L304-L306`).
- `kpi()` (`#L398-L416`): a card with a previous-month subtitle and a spark picture. `ring()` (`#L419-L420`) places a ring picture. `bar()` (`#L423-L430`), `line()` (`#L438-L454`), `table_visual()` (`#L457-L469`), `tiles()` (`#L472-L479`), `textbox()` (`#L482-L483`), `data_limits()` (`#L486-L488`).
- `bookmarks()` (`#L668-L684`): two bookmarks per page with drawers. "filtersOpen" shows the drawer visuals; "filtersClosed" hides them. The buttons refer to them (`#L377-L387`).
- Reuse of v1: `old()` loads a v1 visual by id prefix (`#L321-L323`). The builder reuses from v1: the map and matrix (`#L546-L561`), the data-limits text (`#L487`), the risk table and bar filters (`#L594-L600`), the reorder and forecast filters (`#L620-L627`), the schema string (`#L637`).

**Pages (order from `PAGES`, `#L631-L632`)**

| Page | Builder | Header slicer | Drawer slicers | Visuals (type, bound measure or field) |
|---|---|---|---|---|
| Executive overview | `overview()` `#L492-L514` | Warehouse | Date, Carrier, State, Category | 4 KPI cards: GMV net, GMV gross, Orders, Return rate (Return rate has no spark, `#L501`). OTIF ring. Pill to choose the trend measure (`Trend Metric[Metric]`). Smooth area line of `Trend Value` by month. Text "Trend by month". Bar Top categories by GMV net. Line Return rate by month. Donut GMV net by warehouse |
| Fulfilment and warehouse | `fulfilment()` `#L517-L534` | Warehouse | Date, Carrier | KPI Pick-to-ship (with change). OTIF ring and In-Full ring. KPI Stock on hand and Stock coverage days (no change line). Status strip: 6 status counts in one card. Table "Warehouse scorecard": OTIF %, Pick-to-ship, Coverage days, with data bars |
| Carrier performance | `carrier()` `#L537-L560` | Carrier | Date, Warehouse, State | On-time ring. KPI Avg days late, KPI Orders delivered. Azure map "Deliveries by Bundesland" (copied from v1). Bars On-time % by carrier and Avg days late by carrier. Pivot "On-time % by state and carrier" with a colour heat map (`#L551-L561`) |
| Customer voice | `voice()` `#L564-L581` | Warehouse | Date, Carrier, Category | KPI Reviews, KPI Avg review score, KPI Avg sentiment. Negative and Positive review rings. Line Sentiment by month. Bar Scored reviews by sentiment (excludes unscored). Column Score distribution. Bar Tagged reviews by topic (excludes untagged) |
| Late delivery risk | `late_risk()` `#L584-L601` | Warehouse only | none | KPI Open orders scored, KPI High risk, KPI Medium risk (no change line). Late probability ring. Column Open orders by risk band. Table "Open orders most likely to be late" (order, status, warehouse, state, risk, probability, main factor), filtered to high and medium risk and open statuses (from v1). Data-limits note |
| Demand and reorder | `demand()` `#L604-L628` | Warehouse only | none | 5 KPI cards: Forecast 28 days, Units per day, Actual last 28, Products to reorder, Units to order. Line Units sold and forecast by day (`Date[Date]` axis, `fit=True`). Table "Last and next 28 days" by category and warehouse, with totals. Table "Reorder list" (warehouse, product, category, on hand, reorder point, order, policy source), filtered to quantity above 0 |

**How the filters reach each visual (inferred from the model, section 2.4 and 2.3)**
- Date slicer uses `Date[Date]` (`#L68`). Filters Delivery through the purchase-date relationship, Order Line, Payment, Return, Review and Stock Snapshot.
- Carrier slicer uses `Carrier[Carrier Name]`. It filters `Delivery` (carrier key) and therefore delivery measures. It does **not** reach `Review`, `Order Line` or `Payment` (no relationship, see 2.3).
- State slicer uses `Geography[Region Name]`. It reaches facts through ship-to geography.
- Category slicer uses `Product[Category EN]`. It reaches `Order Line` and `Return`, but not `Review` or `Delivery` (no relationship).

**Watch out (verified by the relationships, needs a visual test)**
- On the **Customer voice** page the carrier slicer and the category slicer do not filter any review measure, because `Review` has no relationship to `Carrier` or `Product`. The page looks filterable but these two are no-ops here. The page note does not say so (inferred from `relationships.tmdl#L83-L93`).
- On the **Demand and reorder** page the date and carrier slicers are absent by design (stated: `docs/report-guide.md#L113`). Fine.

**Other watch-outs for the v2 builder**
- It needs v1 files on disk (`#L17`, `#L321-L323`, `#L487`, `#L637`). If v1 is regenerated (section 3.2), the v2 build can fail or change.
- It needs Pillow and the Windows font path `C:/Windows/Fonts/segoe*.ttf` (`#L31-L32`, stated in the docstring `#L3`). It does not run on Linux or on a machine without Segoe UI.
- Hard-coded values in the header slicers: warehouse codes `HAM`, `DOR`, `MUC` (`#L372`) and carrier names. If a warehouse or carrier code changes, the pill filter silently shows nothing (inferred).
- `model()` only appends. It does not update measures that already exist. So a changed formula in the builder will not reach `_Measures.tmdl` (inferred from `#L174`). The six "vs Previous Month" measures that existed before #172 are not in this generator (inferred from `_Measures.tmdl#L276-L354`).
- `line()` (`#L447`) sets `showMarker` after the style was already copied into the object (`props(**style)` at `#L445`). The change does nothing (observed). Harmless but misleading.

### 3.4 Reports: Watch out (collected)

1. v1 committed JSON differs from `gen_report.py` (5 pages versus 6). Regenerating loses the 6-page version (verified, section 3.2).
2. v2 depends on v1 files and Windows fonts (verified, section 3.3).
3. Customer voice: carrier and category slicers have no effect on reviews (inferred from relationships).
4. Hard-coded warehouse and carrier codes in header slicers (verified in code, impact inferred).
5. Only the warehouse slicer on Late risk and Demand pages (by design, stated).
6. Report-guide: "Pages (v1)" describes the generator, not the committed file (verified).

---

## 4. Real-Time Dashboard: `fabric/bi/rtd_shoppulse.KQLDashboard`

**Files**
- `tools/gen_rtd.py` writes both files. Edit the generator, not the JSON (stated `docs/report-guide.md#L117`).
- `RealTimeDashboard.json` is the output. I checked it against the generator: 8 tiles, 8 queries, 1 page ("Live operations"), 1 time parameter, auto refresh 30 seconds, one `manual-kusto` source. It matches (observed).
- `.platform` (written at `gen_rtd.py#L86-L90`) holds the item name and a logical id made with `uuid5`.

**What the generator does**
- Ids are `uuid5` of names with a fixed namespace (`gen_rtd.py#L13`, `#L18-L19`). Same ids every run, so diffs stay small (stated: `#L4`).
- Two queries are the base of every tile (`gen_rtd.py#L24-L25`):
  ```
  wms_event     | where ingestion_time() between (_startTime .. _endTime) | summarize arg_max(ingestion_time(), *) by event_id
  carrier_event | where ingestion_time() between (_startTime .. _endTime) | summarize arg_max(ingestion_time(), *) by event_id
  ```
  - **Why ingestion time (stated `#L22-L23`):** `event_ts` is replay time, so "last 24 hours" means "ingested in the last 24 hours".
  - **Why dedupe on `event_id` (stated `#L22`):** a replayed window can reach KQL twice.
- Time parameter: "Time range (ingestion)", default 24 hours, passed as `_startTime` and `_endTime` (`gen_rtd.py#L72-L75`).
- Data source: the Dev KQL database. The cluster URI and database id are constants at `gen_rtd.py#L14-L15`. `parameter.yml` swaps them per environment (section 7).

**Tiles (order and KQL in `TILES`, `gen_rtd.py#L28-L55`)**

| Tile | Visual | Logic | Lines |
|---|---|---|---|
| Events in range | card | `union` both streams, deduped, `count()` | `#L30-L31` |
| Events ingested, last 15 min | card | `union` both streams with `ingestion_time() > ago(15m)`, `count_distinct(event_id)`. Ignores the time parameter, so it always shows the last 15 minutes (observed) | `#L32-L33` |
| Late shipments | card | carrier events with a delay reason, `dcount(tracking_id)` | `#L34-L35` |
| Events per minute by stream | timechart | warehouse and carrier, `bin(event_ts, 1m)` (event time, stated in the tile title) | `#L36-L38` |
| Open picks per warehouse | column | latest of PICK, PACK, SHIP per order line and item, not SHIP | `#L39-L42` |
| Carrier status funnel | bar | latest status per tracking id, counted, ordered by a step number | `#L43-L46` |
| Late deliveries by reason and carrier | table | `dcount(tracking_id)` and `count()` by delay reason and carrier | `#L47-L49` |
| Event anomalies | timechart | `series_decompose_anomalies` on events per minute with threshold 2.5, flagged minutes kept | `#L50-L54` |

**Checks against the live Dev numbers** (stated, `docs/report-guide.md#L136`): "Events in range 1,855" matched the e2e counts on 2026-12-05. That is a check on a date, not an automated test.

**Watch out**
- "Open picks" only sees PICK events ingested inside the chosen window. A pick outside the window with no ship looks closed (inferred).
- `dcount` is an estimate in Kusto, while `count_distinct` is used elsewhere (inferred from KQL behaviour; check against your KQL version).
- "Events ingested, last 15 min" does not use the time parameter (observed). That is intended by its title, but a reader might expect the range to apply.
- The anomaly tile uses `make-series` over `event_ts`. Replayed events move the series (inferred, relies on the stated replay design).

---

## 5. Python tools in `fabric/bi/tools/`

| File | Lines | Purpose | Inputs | Outputs | Run |
|---|---|---|---|---|---|
| `gen_report.py` | 336 | writes `rpt_shoppulse` (v1) | the PBIR CLI (`powerbi-report-author`), the model folder | the v1 report folder | `python fabric/bi/tools/gen_report.py` (stated, `#L3`) |
| `build_report_v2.py` | 694 | writes `rpt_shoppulse_v2`, background images, bookmarks, and appends measures to the model | v1 report files, the `ShopPulseApp.json` theme, Pillow, Segoe UI fonts | v2 report folder, PNGs, `_Measures.tmdl` appended, `Trend Metric.tmdl`, `model.tmdl` | `python fabric/bi/tools/build_report_v2.py` (stated, `#L3-L4`) |
| `gen_rtd.py` | 96 | writes `rtd_shoppulse` | constants only | `RealTimeDashboard.json` and `.platform` | `python fabric/bi/tools/gen_rtd.py` (stated, `#L3`) |

**Why generators, not hand-edited JSON (stated):** the report guide says so (`docs/report-guide.md#L57`, `#L117`). The reason given is stable ids and small diffs.

**Watch out**
- `gen_report.py` deletes the existing report folder when it finds a `.platform` (`#L296-L298`). It keeps the logical id only. Any hand edit of the committed 6-page version is lost (verified, section 3.2).
- `build_report_v2.py` is not a full generator. It patches `_Measures.tmdl` in place and needs the v1 report (section 3.3).
- Neither generator has tests. `gen_report.py` relies on the CLI's own validation (`#L331-L332`), which only prints the result and does not fail the run (observed: it uses `check=False`).

---

## 6. Fabric App: `fabric/bi/app`

### 6.1 What it is and how it runs

- **Stated (`README.md#L1-L4`):** an animated operations app on Rayfin. It shows sample data exported from Dev Gold. Write-back is demo only until the settings are filled in.
- **Stated (`fabric/bi/app/README.md#L59-L63`):** five pages, light and dark mode, filters, CSV export, and "Ask ShopPulse". Ask uses rules, no model, no server.
- **Build and run:** root `package.json` (`#L8-L13`) runs npm workspaces; the frontend is `packages/frontend` (Vite, React 19, TypeScript, Vitest). `npm run dev` on port 5173 (`vite.config.ts#L5-L6`).
- **Hosting:** `rayfin/rayfin.yml`. Auth is enabled for Fabric (`#L5-L9`), password login off (`#L10-L11`), a list of allowed redirect addresses (`#L12-L17`, hostnames not copied here), static hosting of `packages/frontend/dist` (`#L20-L26`). Data and functions are off (`#L18-L19`, `#L31-L32`).
- **Deployment:** by hand with a user sign-in, not in CI (stated `README.md#L30-L39`).

### 6.2 Data path: from Gold to the screen

1. `tools/export_fixtures.py` (`fabric/bi/app/tools/export_fixtures.py`) reads Gold through its SQL endpoint and writes `packages/frontend/src/data/fixtures.json` (`#L183-L185`).
   - Usage line (stated `#L3-L4`): run with a secrets file path argument, from the repo root.
   - It finds the Gold workspace and lakehouse ids by reading the Direct Lake expression file (`#L18-L28`). So a change to the model source changes the export.
   - Queries (`QUERIES`, `#L31-L135`), one per key of the JSON: `warehouses`, `regions`, `mapDots`, `shipments`, `riskOrders`, `forecast`, `reorder`, `orders`, `savedDecisions`, `meta`.
   - `orders` (`#L101-L123`) is one row per delivery (one per order): sums of lines, one return total, one review per order (from `MIN`), and the category. No customer columns (stated `#L1-L3`).
   - `savedDecisions` (`#L125-L132`) reads the three `wb_*` tables and returns "not available" if they are missing (`#L171-L178`).
2. `main.tsx` imports the JSON and renders `App` with it (`main.tsx#L3`, `#L10`). `source` is "Sample data from Dev" (`main.tsx#L10`).
3. `App.tsx`:
   - `PAGES` (5 items, `#L18-L24`), default period is the last 90 days (`#L27`).
   - `select()` splits the orders into this period and the one before (`#L45`, `data/metrics.ts#L18-L27`).
   - Risk and reorder are narrowed to the orders in view (`#L59-L65`).
   - Each page gets the rows it needs (`#L141-L157`).

### 6.3 Data modules (pure functions with tests)

| File | Purpose | Key functions and lines |
|---|---|---|
| `data/types.ts` | Shapes of the JSON: `Order`, `Warehouse`, `RiskOrder`, `ForecastRow`, `ReorderRow`, `Decision`, `AppData` | `#L1-L40` |
| `data/metrics.ts` | Filters, period split, KPIs, delay rules, CSV export | `select()` `#L18-L27`; `kpis()` `#L36-L52`; `change()` `#L55-L57`; `isDelayed()` `#L84-L88`; `daysLate()` `#L91-L95`; `toCsv()` `#L104-L113` (escapes leading `= + - @`, stated `#L107`) |
| `data/trend.ts` | Time buckets (weeks counted back from the last day), period compare (percent for counts, points for rates), shipments for the map, warehouse board | `buckets()` `#L19-L32`; `compare()` `#L34-L41`; `shipmentsOf()` `#L44-L55`; `warehouseBoard()` `#L58-L72` |
| `data/shape.ts` | Map projection, truck runs and their stops, the truck position over time, forecast series, weekly totals, the reorder rule | `project()` `#L7-L9`; `truckRuns()` `#L29-L56`; `truckAt()` `#L63-L85`; `series()` `#L94-L102`; `weeklyTotals()` `#L117-L127`; `orderQty()` `#L130-L132` |
| `data/ask.ts` | Rules that read a typed question: topic and filters | rules `#L12-L26`; `parse()` `#L33-L63` |
| `data/writeback.ts` | Types and checks for the three write-back actions, and the demo adapter that never saves | `validate` `#L29-L43` (mirror of the SQL CHECK rules, stated `#L28`); `demoWriteBack` `#L50-L54` |
| `data/udf.ts` | Live adapter: calls the User Data Function `udf_writeback` with the signed-in user's token | `createUdfWriteBack()` `#L12-L42` |
| `lib/auth.ts` | MSAL browser sign-in for write-back. Returns null without the config, so the app stays in demo mode | `writeBackSession()` `#L12-L35`; env names `#L14-L16` |
| `main.tsx` | Loads the session before render and renders `App` | `#L9-L10` |

### 6.4 Screens (each page)

| Page (`App.tsx`) | Screen file | What it shows | Data it uses |
|---|---|---|---|
| Executive Overview | `screens/OverviewScreen.tsx` | Five trend cards (orders, average order value, on-time, return rate, review score). Revenue hero with the chart. Revenue donut by warehouse (click to filter). Top states, customer voice, top categories, review topics | orders, warehouses |
| Delivery Tracking | `screens/TrackingScreen.tsx` with `scenes/MapScene.tsx` | An animated map of trucks per warehouse and carrier (illustrative route), and an order list (delayed, in progress, all, search). Order detail shows the five steps. Flag an order | orders, shipments, warehouses |
| Products & Inventory | `screens/PlanScreen.tsx` | 28-day forecast chart with weekly overrides. "Know better than the forecast?" form (needs a category). Reorder list with a rule editor (safety, reorder point, max) | forecast, reorder |
| Business Operations | `screens/OperationsScreen.tsx` with `scenes/WarehouseScene.tsx` | Six trend cards (on time, in full, pick to ship, returns, refunds, freight). Warehouse picker. Animated warehouse, orders by status, on-time by carrier | orders, warehouses |
| Decision Workspace | `screens/DecisionsScreen.tsx` (action log) and `screens/RiskScreen.tsx` (risk list) | Log of this session's flags, overrides and policies, with CSV export. Late-risk orders with flag button | riskOrders, savedDecisions |

Presentation-only files: `components/hero.tsx` (charts, trend cards), `components/charts.tsx` (words, panels, bar lists), `components/ui.tsx` (number format, tooltip, plot size, `useProcessing`), `components/Robot.tsx` (the helper figure), `scenes/*` (animation).

### 6.5 "Ask ShopPulse" (typed questions are keyword rules, not AI)

- **Verified:** no network call in the chat code. `Chat.tsx` imports only the local rules and the data (`components/Chat.tsx#L1-L8`). The only `fetch` in the app is in `udf.ts#L12`, for write-back.
- **Typed questions:** `parse()` in `data/ask.ts`.
  1. Lower-case the text and remove accents and punctuation (`#L28-L29`).
  2. Read a period: "last 7/14/30/90 days", "last week", "last month", "last quarter", "all time" (`#L37-L43`).
  3. Find a category: the longest category name in the text wins (`#L45-L51`).
  4. Find a state (region) or a warehouse. "to Hamburg" means the customer's state, and "Hamburg" alone means the warehouse (`#L53-L58`, stated in the comment).
  5. Pick the topic by the first matching rule (`#L60-L61`). Order matters: narrow topics first (comment `#L11`). For example "reorder" comes before "stock", and "missing" (profit, cost, target) comes first so that "what is our profit" says it is not in the data.
- **Answers:** `answer()` in `components/Chat.tsx#L93-L142`. Named filters replace the page filters for that answer. Forecast, stock, reorder and risk ignore the period (stated in the code comment `#L137`).
- **Ready-made questions:** `QUESTIONS` (`Chat.tsx#L18-L87`), six questions, each answered from the filtered rows with a small chart. Labelled "Not a language model" (stated `#L17`).
- **Tests:** `data/ask.test.ts` checks the parse results for six questions and that every topic gives a sentence (`ask.test.ts#L11-L26`).

**Watch out**
- **Race in ready questions (inferred from code, not run):** `show()` (`Chat.tsx#L177-L180`) adds a pending entry, then a timer sets **every** pending entry to its own answer (`#L179`). The ready buttons (`ask()`, `#L181-L186`, buttons at `#L214`) are not disabled while an answer is pending, unlike the typed form (`#L224`). If a second ready question is clicked within 700 ms, the first timer fills both entries with the first answer. Test in the browser before relying on it.
- The app's "Products to reorder" and the chat answer to "What should we reorder?" use `reorder`, which is capped at 60 rows in the export (`export_fixtures.py#L93`). See section 9.

### 6.6 Write-back (demo by default)

- **Modes:** `App.tsx#L42-L43`: live only when there is a session and the user has signed in. Otherwise `demoWriteBack` is used. Stated: "Write-back is in demo mode: nothing is saved." (`App.tsx#L161`).
- **Three actions:** flag a delivery (`FlagDialog.tsx`, `FLAG_TYPES` in `writeback.ts#L8`), forecast override (`PlanScreen.tsx#L98-L113`), reorder policy (`PlanScreen.tsx#L115-L128`).
- **Checks before the call:** `validate` (`writeback.ts#L29-L43`) and the same checks again in `udf.ts` before it sends anything (`udf.ts#L16-L17`). Tests: `udf.test.ts#L32-L37`.
- **Call:** `POST` to the function invoke address with the user's bearer token (`udf.ts#L13`, `#L18-L22`). Parameters are camelCase (`udf.ts#L29`, stated: Fabric rejects underscores). The result counts as saved only when the reply says `Succeeded` and `saved: true` (`udf.ts#L24`). Tests check this (`udf.test.ts#L25-L31`).
- **Not proven yet (stated):** `README.md#L16-L17` says the invoke call and the sign-in popup from the hosted app are not yet proven. `docs/report-guide.md#L143` says the same.
- **Sign-in:** MSAL popup with the Power BI UserDataFunction scope (`lib/auth.ts#L16`). The config comes from `.env.*.local` files (names at `auth.ts#L14-L16`, values not in repo; `.env.example` lists them empty, `packages/frontend/.env.example#L4-L9`).

**Watch out**
- Flags, overrides and policies live in React state for the session (`App.tsx#L39-L41`). The Decision Workspace says "this session" (stated, `DecisionsScreen.tsx#L29-L31`). A reload drops them unless the function saved them.
- `main.tsx#L9` awaits the sign-in setup before the first render. An error in the MSAL setup blocks the whole app (inferred).
- `PlanScreen` levels: the policy form keeps one shared `levels` state for all rows (`PlanScreen.tsx#L85`, `#L119-L121`). It opens with the current values, so this is fine for one row at a time (observed).

### 6.7 Tests in the app

| Test file | What it checks | Lines |
|---|---|---|
| `ask.test.ts` | Typed questions parse to the right topic and filters; every topic answers with text | `#L11-L26` |
| `metrics.test.ts` | One row per order, period split with no overlap, groups sum to totals, no change without a previous value, delay rule and CSV escaping | `#L10-L36` |
| `trend.test.ts` | Buckets are full windows, board counts from orders in view, percent vs points | `#L10-L35` |
| `shape.test.ts` | Trucks carry every parcel once, unload stop by stop, weekly totals add up, Monday rule, reorder rule, write-back table constraints, no false "saved" in demo | `#L9-L55` |
| `udf.test.ts` | Parameters and URL, token, no call for invalid input, never "saved" on failure | `#L8-L37` |
| `feedback.test.ts` | Days late, series sums, product naming | `#L9-L28` |

These are unit tests of pure functions. They do not test the screens, the chat race above, or the live write-back. Run with `npm test` (`README.md#L25`, stated). The tests read `fixtures.json`, so the tests depend on the snapshot.

### 6.8 App: Watch out (collected)

1. "Ask" race for ready questions (inferred from code, section 6.5).
2. `RiskScreen.tsx#L11-L17` says its factor names are the same as the DAX measure `Main Risk Factor`. Three names are not in the DAX `SWITCH` (`dist_wh_km`, `dist_seller_km`, `volume_cm3`, `_Measures.tmdl#L182-L193`). In the report they show as raw text (verified by comparing the lists).
3. Reorder list is capped at 60 rows in the export (`export_fixtures.py#L93`). "Products to reorder" and "Units to order" in the app can differ from the report (verified; impact inferred).
4. Reviews are reduced to the minimum score and the first sentiment per order (`export_fixtures.py#L108-L109`). The report counts each review. Averages can differ (inferred).
5. Each order has one category: the `MAX` of its items (`#L104`). Mixed-category orders are shown in one category, so category slicers and category rankings count the full gross under one name (inferred).
6. `fabric/bi/app/README.md#L54-L55` says the app "has no sign-in or Rayfin client code yet". The code has MSAL sign-in (`lib/auth.ts`) and `rayfin.yml` enables auth (`#L5-L9`). The README is partly out of date (verified).
7. `@microsoft/rayfin-client` and `@microsoft/rayfin-connectors` are dependencies but no file in `src` imports them (verified by grep). Dead weight, or left for the live-data step (inferred).
8. Typing shortcut `groupSum(scoped.forecast as never, ...)` (`Chat.tsx#L133-L134`) bypasses types. Works, but it hides shape errors.
9. `rayfin.yml` lists the ports 5174 (`#L14-L15`) that `vite.config.ts` does not use (port 5173). Harmless if unused (inferred).
10. The app's KPI definitions are not the model's (inferred): the app's "orders" are `fact_delivery` rows (`export_fixtures.py#L110`), the model's "Orders" are distinct order ids in `Order Line`. They match in this data only if every order has both (inferred).
11. The footer and the "Orders up to" date use the last order date from `meta` (`App.tsx#L44`, `#L85`). Correct for the snapshot; it does not update live (observed).

---

## 7. `fabric/bi/parameter.yml` (deployment swaps)

**Purpose (stated `parameter.yml#L1-L4`):** the find-and-replace rules that fabric-cicd runs on each deploy. Git holds Dev ids. Each Dev, Test and Prod deploy replaces them with the same environment's ids, looked up by name with the deploying identity, so no Test or Prod id lives in the repo.

| Entry | Lines | What it replaces | Item type | Why (stated) |
|---|---|---|---|---|
| 1 | `#L6-L10` | the Dev data workspace id, used in the Direct Lake expression | `SemanticModel` | the model reads Gold of the same environment (`#L2-L4`) |
| 2 | `#L12-L17` | the Dev `lh_gold` lakehouse id | `SemanticModel` | same as entry 1 |
| 3 | `#L19-L23` | the Dev KQL query URI (cluster) of `eh_shoppulse` | `KQLDashboard` | the real-time dashboard has its source in Git (`#L18`) |
| 4 | `#L25-L30` | the Dev KQL database id of `kqldb_shoppulse` | `KQLDashboard` | same as entry 3 |

**Checks I made (observed)**
- The find values match the constants in `expressions.tmdl#L4` (ids are in the file, not copied here) and in `gen_rtd.py#L14-L15`. If one changes without the other, the replace finds nothing.
- The report `definition.pbir` uses a relative path to the model, so no entry is needed for the reports (observed).
- `export_fixtures.py` reads the same expression file to find the Gold ids (`#L18-L28`). Changing the expression format breaks both the deploy and the export (inferred).

**Watch out:** the file has no test. A mismatch shows up only on deploy. Keep the Dev ids in `expressions.tmdl`, `gen_rtd.py` and this file in step (inferred).

---

## 8. Tests in `tests/dax/`

### 8.1 `test_kpis.py`

- **Gate (stated `#L6-L12`, observed `#L27-L28`):** the whole module is skipped unless `SHOPPULSE_DAX_WORKSPACE` is set. `python -m pytest tests/` on its own runs nothing here.
- **How it works:**
  - the DAX side: `xmla_query.ps1` runs each expression on the deployed model over XMLA as a service principal (`#L94-L113`). Stated reason: `executeQueries` rejects service principals on models with RLS, and workspace Contributors are not filtered over XMLA (`#L96-L97`).
  - the SQL side: a T-SQL query on the Gold SQL endpoint, after a refresh of the endpoints (`#L116-L134`).
  - the test passes when the two values differ by at most 0.01 percent (`#L30`, `#L137-L144`).
- **Cases:** 30 rows in `CASES` (`#L36-L81`). They cover 28 distinct measures, plus two BY variants: `GMV Gross BY` (`#L58-L59`) and `Expected Late % Recommended BY` (`#L79-L80`).
- **Gaps (observed):** 60 of 88 measures have no check, including every comparison, every spark and ring, `Avg Days Late`, `Late Delivery %`, `Main Risk Factor`, and `Recommended Carrier`.
- **Dependency (observed):** `refresh_sql_endpoints` comes from `generator/e2e` (`#L121`), outside `fabric/bi`.

### 8.2 `test_rls.py`

- Two checks (stated `#L1-L9`): under `Region BY`, the model returns only BY rows from `Carrier Recommendation` and `Delivery Risk`; under `All regions`, the result equals no role.
- **How the role is applied:** the XMLA connection property `Roles=` (`#L4`, `xmla_query.ps1#L33`), because "Test as role" in the portal fails with SSO (stated `#L3`).
- **Skip rules (observed):** skipped without the workspace variable (`#L24-L25`), and skipped unless the service principal is a workspace Admin (`#L31-L49`). So a run without admin rights passes without testing anything.
- **Gap:** the test does not check the customer-facing tables (`Delivery`, `Order Line`, `Review`), only the two named tables. The guide's statement that every fact with a customer follows the role (stated `docs/report-guide.md#L15`) is not tested.

### 8.3 `xmla_query.ps1`

- Runs one DAX expression or query over XMLA with ADOMD.NET (`#L15-L29`). Credentials come from environment variables, never arguments (stated `#L1-L2`). Needs PowerShell 7 (`#L3`).
- `-Role` adds `Roles=<name>` to the connection (`#L11`, `#L33`).
- Output: one value, or JSON rows for a full query (`#L40-L51`).

**Watch out**
- The tests need Windows-style tooling (pwsh, ADOMD.NET from SSMS). They do not run in CI as written (inferred from the skip reasons).
- Only 28 of 88 measures are checked. A green run says little about the other 60 (observed).

---

## 9. `docs/report-guide.md` as a source: what it says and whether the code agrees

| Guide claim | Code check | Result |
|---|---|---|
| Values checked by `test_kpis.py` (#72) (`#L3`) | Test exists; skipped without a workspace; 28 measures | Partly true (see 8.1) |
| OTIF, on-time and in-full count only orders with a known flag (`#L7`) | Every percentage divides by known-flag rows (`_Measures.tmdl#L53-L66`) | True |
| Facts filter by their own date; Delivery has inactive dates; use `USERELATIONSHIP` (`#L8`) | Relationships exist; no `USERELATIONSHIP` anywhere in `fabric/bi` | Rule not implemented (see 2.3) |
| Stock is a balance; Gold keeps rows only on movement days (`#L9`) | `Stock On Hand` takes the last balance on or before the date (`#L109-L120`) | True as written |
| Customers are pseudonymised; SCD2 versions at purchase (`#L10`) | `Customer Pseudo ID` hidden and counted; keys point to versions | True |
| No free text in the model (`#L11`) | `Review` has score, label, score value, topic only (`Review.tmdl`) | True |
| One static role per Bundesland, 16 roles (`#L15`) | 16 roles, `Customer[Region Code]` filter | True |
| Workspace admins and members bypass roles (`#L16`) | Not checkable here (service behaviour) | Stated, not verified |
| Stock is not filtered; Verified 2026-12-04 GMV €608.52 for BY (`#L17`, `#L21`) | Stock not filtered (`Stock Snapshot.tmdl`, no role); the figure is a dated claim | Stated, not checked here |
| v1 pages generated by `gen_report.py` (`#L57`, `#L61-L68`) | Generator writes 5 pages; committed report has 6 | False for the committed file (see 3.2) |
| Forecast page: four DS tables, single-direction relationships, TREATAS for Bundesland (`#L73-L77`) | Matches `relationships.tmdl` and measures | True |
| Forecast: "about 29% off on daily totals" (`#L110`) | Not computed in code here | Stated, not checked |
| Write-back pages in Phase 9 (`#L69`) | No write-back visual in v1 or v2 | Future work (stated) |
| RTD tiles, Dev source, ingestion time (`#L117-L136`) | Matches `gen_rtd.py` and the JSON | True |
| Fabric App: "Three screens" (`#L140-L143`) | App has five pages (`App.tsx#L18-L24`) | False (stale) |
| Fabric App: write-back calls `udf_writeback` once settings are filled in (`#L143`) | `udf.ts` and `lib/auth.ts` exist | True, not proven live (stated) |

**Stale parts of the guide:** the v1 page table, and the Fabric App section (three screens, and the old screen names "Live floor", "Risk orders", "Forecast and reorder").

---

## 10. Watch out (all items, by severity)

**Most important**
1. **Committed v1 report and its generator disagree** (verified). Regenerating loses the 6-page version and breaks v2 (`gen_report.py#L298`, `build_report_v2.py#L17`, `#L321-L323`).
2. **Customer voice slicers do nothing for reviews** (inferred from relationships `relationships.tmdl#L83-L93`; needs a visual test). Carrier and category slicers look active but do not filter review measures.
3. **Regional forecast comparison** (inferred). Region managers compare regional sales with a national forecast (`_Measures.tmdl#L211-L232`, `relationships.tmdl`).
4. **"Ask" race for ready questions** (inferred from code, `Chat.tsx#L177-L186`). Could show the wrong answer under a question.
5. **Reorder list capped at 60** in the app (verified, `export_fixtures.py#L93`). The app's reorder numbers and chat answer can differ from the report.

**Fix or confirm**
6. **Risk factor labels differ** from the DAX measure for three factors (verified, `RiskScreen.tsx#L12-L17`, `_Measures.tmdl#L182-L193`).
7. **`Return Rate` uses two date axes** (stated intent, inferred risk, `_Measures.tmdl#L99-L102`).
8. **`Recommended Carrier` picks by hash maximum** (inferred, `_Measures.tmdl#L244-L250`).
9. **Inactive date relationships are unused** while the guide says to use them (verified, `relationships.tmdl#L21-L29`).
10. **Hard-coded warehouse and carrier codes** in the header slicers (verified, `build_report_v2.py#L372`).

**Tests and gaps**
11. **Only 28 of 88 measures are tested, and the tests skip by default** (verified, `test_kpis.py#L27-L28`, section 8).
12. **RLS test skips without workspace Admin** (verified, `test_rls.py#L41-L49`). It checks only two tables.
13. **Review aggregation (MIN) and category (MAX) in the app export** change averages and category totals versus the report (inferred, `export_fixtures.py#L104`, `#L108-L109`).
14. **`build_report_v2.py` needs v1 files, Pillow, and Windows fonts** (verified) and cannot be rebuilt on a clean machine without them.
15. **`gen_report.py` never fails on validation** (observed, `check=False`, `#L331`).

**Smaller**
16. Chart axis and sort details: `line()` `showMarker` is set after the style is copied (verified, `build_report_v2.py#L445-L447`).
17. `Avg Days Late vs Previous Month` shows a percentage for days (inferred, `_Measures.tmdl#L583-L595`).
18. `Avg Daily Issues 30d` always divides by 30 (inferred, `_Measures.tmdl#L122-L129`).
19. `README.md` says "no sign-in or Rayfin client code yet" but sign-in exists (verified, `fabric/bi/app/README.md#L54-L55`, `lib/auth.ts`).
20. Unused Rayfin packages in `package.json` (verified by grep).
21. Chat cast `as never` (verified, `Chat.tsx#L133`).
22. `RiskScreen` says "the same as" the DAX list (see 6).
23. `parameter.yml` has no test; ids must agree in three files (inferred, section 7).
24. Guide: "Three screens" and "Pages (v1)" are stale (verified, section 9).

---

## 11. How to rebuild part C (order and why)

Build in this order, because each step needs the one before.

1. **Model tables** from Gold. Start with the dimensions (`Date`, `Carrier`, `Geography`, `Warehouse`, `Product`, `Customer`, `Seller`, `Time`), then the facts. Hide keys. Set sort-by for month and weekday names. Source: `tables/*.tmdl` (section 2.2).
2. **Relationships.** Facts to dimensions, single direction. Add the inactive date relationships only if you will write `USERELATIONSHIP` (section 2.3).
3. **RLS roles.** One per region. Filter `Customer[Region Code]` and `Carrier Recommendation[Region Code]` (section 2.4). Test with `test_rls.py` before you trust it.
4. **Measures.** Base measures first (45), then comparison helpers (21), then the picture and status measures (22). Write one test per base measure against SQL on Gold (section 2.5, section 8).
5. **Report v1** with a generator, not by hand. Keep the generator as the only source (section 3.2). Fix the drift first.
6. **Report v2** only after v1 is stable. Use the builder for backgrounds, drawers and bookmarks (section 3.3).
7. **Real-time dashboard** from `gen_rtd.py` (section 4).
8. **Fabric App** last, because it needs a snapshot export first (section 6.2), then screens, then write-back (section 6.6).
9. **Deployment swaps** in `parameter.yml`, checked against the three files that hold the ids (section 7).

**Questions you should be able to answer after reading**
- Why is the model Direct Lake and why is one expression used for every table? (section 2.1)
- Why is `Customer` the only table the RLS role filters, and why does that reach the facts? (section 2.4)
- Why do `OTIF %` and `On-Time %` skip orders with an unknown flag? (section 2.5.2)
- Why does `Stock On Hand` use a "last balance" rule and not a sum? (section 2.5.4)
- What is `Comparison Month End` for and why is it hidden? (section 2.5.9)
- Why do the report's images come from DAX measures? (section 2.5.10)
- How does a report stay in step with the model? (section 3.1)
- Why does the real-time dashboard use ingestion time and dedupe by `event_id`? (section 4)
- How is "Ask ShopPulse" answered without a model? (section 6.5)
- What happens when someone clicks "Flag delay" in demo mode? (section 6.6)

---

_This walkthrough is a snapshot of `6d52c45`. Reasons marked (inferred) need a check in a deployed workspace before they are used as facts._
