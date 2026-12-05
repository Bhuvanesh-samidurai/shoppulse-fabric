"""KPI measures of sm_shoppulse (_Measures table). Each measure: (folder, name, format, description, DAX). Used by gen_model.py."""

T = "\t"
EUR = '\\€#,0.00'
M = [
    ("Sales", "GMV Gross", EUR, "Gross merchandise value incl. 19%/7% VAT, EUR (order date)", "SUM('Order Line'[Gross Amount])"),
    ("Sales", "GMV Net", EUR, "Merchandise value excl. VAT, EUR (order date)", "SUM('Order Line'[Net Amount])"),
    ("Sales", "VAT Amount", EUR, "VAT on order lines, EUR", "SUM('Order Line'[VAT Amount])"),
    ("Sales", "Freight", EUR, "Freight charged on order lines, EUR", "SUM('Order Line'[Freight Amount])"),
    ("Sales", "Orders", "#,0", "Distinct orders with at least one line", "DISTINCTCOUNT('Order Line'[Order ID])"),
    ("Sales", "Order Lines", "#,0", "Order items (one unit each in this data)", "COUNTROWS('Order Line')"),
    ("Sales", "Avg Order Value", EUR, "GMV Gross per order", "DIVIDE([GMV Gross], [Orders])"),
    ("Sales", "Customers", "#,0", "Distinct people (pseudonymised) who ordered", "COUNTROWS(SUMMARIZE('Order Line', Customer[Customer Pseudo ID]))"),
    ("Sales", "Payment Amount", EUR, "Payments received, EUR", "SUM(Payment[Amount])"),
    ("Fulfilment", "Orders Delivered", "#,0", "Orders with a delivery time (purchase date)", "CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Delivered Time]))"),
    ("Fulfilment", "On-Time %", "0.0%", "Delivered before the end of the promised date, of orders whose on-time flag is known",
     "DIVIDE(CALCULATE(COUNTROWS(Delivery), Delivery[Is On Time] = TRUE()), CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Is On Time])))"),
    ("Fulfilment", "In-Full %", "0.0%", "All ordered items shipped, of orders whose in-full flag is known (needs warehouse SHIP events)",
     "DIVIDE(CALCULATE(COUNTROWS(Delivery), Delivery[Is In Full] = TRUE()), CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Is In Full])))"),
    ("Fulfilment", "OTIF %", "0.0%", "On time and in full, of orders where both flags are known",
     "DIVIDE(CALCULATE(COUNTROWS(Delivery), Delivery[Is OTIF] = TRUE()), CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Is OTIF])))"),
    ("Fulfilment", "Late Delivery %", "0.0%", "Delivered after the promised date, of orders whose on-time flag is known",
     "DIVIDE(CALCULATE(COUNTROWS(Delivery), Delivery[Is On Time] = FALSE()), CALCULATE(COUNTROWS(Delivery), NOT ISBLANK(Delivery[Is On Time])))"),
    ("Fulfilment", "Avg Delivery Days", "#,0.0", "Purchase to delivery, days", "AVERAGE(Delivery[Delivery Days])"),
    ("Fulfilment", "Avg Pick-to-Ship Hours", "#,0.0", "First pick to handover to the carrier, hours", "AVERAGE(Delivery[Pick To Ship Hours])"),
    ("Fulfilment", "Avg Days Late", "#,0.0", "For late orders: days between the promised date and delivery (carrier delay)",
     """AVERAGEX(
				FILTER(Delivery, Delivery[Is On Time] = FALSE()),
				VAR k = Delivery[Promised Date Key]
				RETURN DATEDIFF(DATE(INT(k / 10000), MOD(INT(k / 100), 100), MOD(k, 100)), Delivery[Delivered Time], DAY)
			)"""),
    ("Returns", "Returned Items", "#,0", "Items received back at a warehouse (return date)", "SUM('Return'[Quantity])"),
    ("Returns", "Return Rate", "0.0%", "Returned items per order line in the same period", "DIVIDE([Returned Items], [Order Lines])"),
    ("Returns", "Refund Amount", EUR, "Gross amount of returned lines, EUR", "SUM('Return'[Refund Amount])"),
    ("Stock", "Stock On Hand", "#,0", "Units on hand at the end of the selected period: last balance per warehouse and product on or before the last selected date",
     """VAR d = MAX('Date'[Date Key])
			VAR pairs = CALCULATETABLE(
				SUMMARIZE('Stock Snapshot', 'Stock Snapshot'[Warehouse Key], 'Stock Snapshot'[Product Key]),
				REMOVEFILTERS('Date'), 'Stock Snapshot'[Snapshot Date Key] <= d)
			RETURN SUMX(pairs,
				VAR k = CALCULATE(MAX('Stock Snapshot'[Snapshot Date Key]), REMOVEFILTERS('Date'), 'Stock Snapshot'[Snapshot Date Key] <= d)
				RETURN CALCULATE(SUM('Stock Snapshot'[On Hand Qty]), REMOVEFILTERS('Date'), 'Stock Snapshot'[Snapshot Date Key] = k))"""),
    ("Stock", "Avg Daily Issues 30d", "#,0.0", "Units picked per day over the 30 days up to the last stock movement in the selected period",
     """VAR _lastKey = CALCULATE(MAX('Stock Snapshot'[Snapshot Date Key]), 'Stock Snapshot'[Snapshot Date Key] <= MAX('Date'[Date Key]))
			VAR _endDate = LOOKUPVALUE('Date'[Date], 'Date'[Date Key], _lastKey)
			RETURN DIVIDE(CALCULATE(SUM('Stock Snapshot'[Issues Qty]), REMOVEFILTERS('Date'), 'Date'[Date] > _endDate - 30, 'Date'[Date] <= _endDate), 30)"""),
    ("Stock", "Stock Coverage Days", "#,0.0", "Days the stock on hand lasts at the recent pick rate", "DIVIDE([Stock On Hand], [Avg Daily Issues 30d])"),
    ("Customer voice", "Reviews", "#,0", "Customer reviews (review date)", "COUNTROWS(Review)"),
    ("Customer voice", "Avg Review Score", "0.00", "Average star score, 1 to 5", "AVERAGE(Review[Score])"),
    ("Customer voice", "Avg Sentiment", "0.00", "Average LLM sentiment score, -1 (negative) to 1 (positive), reviews with text only", "AVERAGE(Review[Sentiment Score])"),
    ("Customer voice", "Negative Review %", "0.0%", "Share of reviews with text labelled negative by the LLM",
     """DIVIDE(CALCULATE([Reviews], Review[Sentiment Label] = "negative"), CALCULATE([Reviews], NOT ISBLANK(Review[Sentiment Label])))"""),
    # Ops monitoring (#77) on Silver ops.run_log; times are UTC
    ("Ops", "Last Success", "yyyy-mm-dd hh:nn", "End time (UTC) of the last succeeded run",
     "CALCULATE(MAX('Run Log'[Ended At]), 'Run Log'[Status] = \"succeeded\")"),
    ("Ops", "Minutes Since Success", "#,0", "Minutes between the last succeeded run and now (UTC)",
     "VAR t = [Last Success] RETURN IF(NOT ISBLANK(t), DATEDIFF(t, UTCNOW(), MINUTE))"),
    ("Ops", "Freshness", "", "Stale when the last succeeded run is more than 30 minutes old (meaningful while the micro-batch schedule is on)",
     "VAR m = [Minutes Since Success] RETURN IF(ISBLANK(m), \"No run\", IF(m > 30, \"Stale\", \"OK\"))"),
    ("Ops", "Last Rows In", "#,0", "Rows read by the last succeeded run",
     "VAR t = [Last Success] RETURN CALCULATE(SUM('Run Log'[Rows In]), 'Run Log'[Status] = \"succeeded\", 'Run Log'[Ended At] = t)"),
    ("Ops", "Last Rows Out", "#,0", "Rows written by the last succeeded run",
     "VAR t = [Last Success] RETURN CALCULATE(SUM('Run Log'[Rows Out]), 'Run Log'[Status] = \"succeeded\", 'Run Log'[Ended At] = t)"),
    ("Ops", "Last Rows Quarantined", "#,0", "Rows quarantined by the last succeeded run",
     "VAR t = [Last Success] RETURN CALCULATE(SUM('Run Log'[Rows Quarantined]), 'Run Log'[Status] = \"succeeded\", 'Run Log'[Ended At] = t)"),
    ("Ops", "Last Watermark", "", "Watermark stored by the last succeeded run",
     "VAR t = [Last Success] RETURN CALCULATE(MAX('Run Log'[Watermark]), 'Run Log'[Status] = \"succeeded\", 'Run Log'[Ended At] = t)"),
    ("Ops", "Failed Runs 24h", "#,0", "Failed runs that started in the last 24 hours (UTC)",
     "CALCULATE(COUNTROWS('Run Log'), 'Run Log'[Status] = \"failed\", 'Run Log'[Started At] >= UTCNOW() - 1) + 0"),
    ("Ops", "Run Minutes", "#,0.0", "Average run duration in minutes",
     "AVERAGEX(FILTER('Run Log', NOT ISBLANK('Run Log'[Ended At])), DATEDIFF('Run Log'[Started At], 'Run Log'[Ended At], SECOND)) / 60"),
    ("Ops", "Micro-batch Minutes", "#,0.0", "Average nb_silver_microbatch duration in minutes",
     "CALCULATE([Run Minutes], 'Run Log'[Target Table] = \"ops.microbatch\")"),
    ("Ops", "Last Micro-batch", "", "Status and start time (UTC) of the latest micro-batch run",
     ("VAR t = CALCULATE(MAX('Run Log'[Started At]), 'Run Log'[Target Table] = \"ops.microbatch\") "
     "RETURN IF(NOT ISBLANK(t), CALCULATE(MAX('Run Log'[Status]), 'Run Log'[Target Table] = \"ops.microbatch\", 'Run Log'[Started At] = t) & \" at \" & FORMAT(t, \"yyyy-mm-dd hh:nn\") & \" UTC\")")),
]

def render():
    out = ["table _Measures", ""]
    for folder, name, fmt, desc, dax in M:
        out.append(f"{T}/// {desc}")
        if "\n" in dax:
            out.append(f"{T}measure '{name}' = ```")
            out.append(f"{T}{T}{T}" + dax.strip())
            out.append(f"{T}{T}{T}```")
        else:
            out.append(f"{T}measure '{name}' = {dax}")
        if fmt:
            out.append(f"{T}{T}formatString: {fmt}")
        out.append(f"{T}{T}displayFolder: {folder}")
        out.append("")
    out += [f"{T}column Dummy", f"{T}{T}dataType: string", f"{T}{T}isHidden", f"{T}{T}summarizeBy: none", f"{T}{T}sourceColumn: [Dummy]", "",
            f"{T}partition _Measures = calculated", f"{T}{T}mode: import", f"{T}{T}source = ROW(\"Dummy\", BLANK())", ""]
    return "\n".join(out)
