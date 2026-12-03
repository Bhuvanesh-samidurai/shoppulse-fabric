# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

%run nb_silver_lib

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# nb_silver_selftest (owner: DE1, issue #35)
# Spark unit tests for nb_silver_lib, run inside Fabric (the laptop has no Java/Spark).
# Uses scratch Delta tables under lh_silver Files/_selftest/<run_id>/ with the real Silver schemas and CHECK
# constraints; never writes to a real table or to ops.run_log. Removes the scratch folder at the end.
# Fails (raises) on the first broken expectation. Started by tests/pipelines/test_silver_fabric.py.
import datetime as dt
from decimal import Decimal

from pyspark.sql import Row

ctx = Ctx("nb_silver_selftest", "stest")
SCRATCH = f"{ctx.silver}/Files/_selftest/{ctx.run_id}"
SALT = "selftest-salt"
TS = dt.datetime(2025, 1, 1, 12, 0)
checks_run = []


def scratch_table(name, layer="silver"):
    """Scratch copy of <layer>.<name>: same schema; CHECK constraints come from the real table.
    Gold copies keep the -1 unknown member row."""
    path = f"{SCRATCH}/{name}"
    real = spark.read.format("delta").load(ctx.path(layer, name))
    seed = real.filter(f"`{real.columns[0]}` = -1") if layer == "gold" else spark.createDataFrame([], real.schema)
    seed.write.format("delta").save(path)
    return path


def run(name, src_and_checks, key):
    src, checks = src_and_checks
    schema = spark.read.format("delta").load(ctx.silver_path(name)).schema
    src = src.withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(ctx.run_id))
    good, bad = conform(src, schema, table_constraints(ctx.silver_path(name)), checks)
    if bad.count():
        bad.write.format("delta").mode("append").option("mergeSchema", "true").save(f"{SCRATCH}/_quarantine_{name}")
    ins, upd, dele = sync(good, f"{SCRATCH}/{name}", key)
    return {"inserted": ins, "updated": upd, "deleted": dele, "quarantined": bad.count()}


def expect(label, actual, wanted):
    if actual != wanted:
        raise AssertionError(f"{label}: expected {wanted!r}, got {actual!r}")
    checks_run.append(label)


def read(name):
    return spark.read.format("delta").load(f"{SCRATCH}/{name}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def test_geography():
    scratch_table("geography")
    src = spark.createDataFrame([
        Row(postal_code="10115", city="Berlin", region_code="BE", region_name="Berlin", lat=52.5, lon=13.4),
        Row(postal_code="80331", city="Muenchen", region_code="BY", region_name="Bayern", lat=48.1, lon=11.6),
        Row(postal_code="1234", city="Bad PLZ", region_code="BY", region_name="Bayern", lat=None, lon=None),
        Row(postal_code="99999", city="Nowhere", region_code="XX", region_name="Unknown", lat=None, lon=None),
    ])
    expect("geography run 1", run("geography", build_geography(src), ["postal_code"]),
           {"inserted": 2, "updated": 0, "deleted": 0, "quarantined": 2})
    expect("geography rerun is a no-op", run("geography", build_geography(src), ["postal_code"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 2})
    macro = {r.postal_code: r.macro_region for r in read("geography").collect()}
    expect("macro_region", macro, {"10115": "Ost", "80331": "Sued"})
    reasons = sorted(r._reason for r in read("_quarantine_geography").select("_reason").distinct().collect())
    expect("geography quarantine reasons", reasons, ["check plz_format failed", "macro_region is NULL"])


def test_customer():
    scratch_table("customer")
    geo = read("geography")
    rows = [
        Row(customer_id="c1", customer_unique_id="u1", postal_code="10115", city="Berlin", region_code="BE", created_at=TS, changed_at=TS),
        Row(customer_id="c2", customer_unique_id="u2", postal_code="80331", city="Muenchen", region_code="BY", created_at=TS, changed_at=TS),
        Row(customer_id="c3", customer_unique_id=None, postal_code="10115", city="Berlin", region_code="BE", created_at=TS, changed_at=TS),
        Row(customer_id="c4", customer_unique_id="u4", postal_code="55555", city="Unknown", region_code="RP", created_at=TS, changed_at=TS),
    ]
    src = spark.createDataFrame(rows)
    expect("customer run 1", run("customer", build_customer(src, geo, SALT), ["customer_id"]),
           {"inserted": 2, "updated": 0, "deleted": 0, "quarantined": 2})
    first = {r.customer_id: r.customer_pseudo_id for r in read("customer").collect()}
    expect("customer rerun is a no-op", run("customer", build_customer(src, geo, SALT), ["customer_id"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 2})
    second = {r.customer_id: r.customer_pseudo_id for r in read("customer").collect()}
    expect("pseudonym stable across runs", second, first)
    import hashlib
    expect("pseudonym = sha256(unique_id + salt)", first["c1"], hashlib.sha256(b"u1" + SALT.encode()).hexdigest())
    expect("no customer_unique_id column in Silver", "customer_unique_id" in read("customer").columns, False)
    reasons = sorted(r._reason for r in read("_quarantine_customer").select("_reason").distinct().collect())
    expect("customer quarantine reasons", reasons, ["check fk_postal_code failed", "customer_pseudo_id is NULL"])
    # c2 moves to Berlin, c1 is deleted in the source (GDPR)
    changed = spark.createDataFrame([rows[1].asDict() | {"postal_code": "10115", "city": "Berlin", "region_code": "BE"}])
    expect("customer change + delete", run("customer", build_customer(changed, geo, SALT), ["customer_id"]),
           {"inserted": 0, "updated": 1, "deleted": 1, "quarantined": 0})
    expect("customer after change", [(r.customer_id, r.city) for r in read("customer").collect()], [("c2", "Berlin")])


def test_product():
    scratch_table("product")
    cat = spark.createDataFrame([Row(category_code="livros", category_en="books", category_de="Buecher")])
    mat = spark.createDataFrame([
        Row(material_id="p1", category_code="livros", weight_g=500, length_cm=2, height_cm=3, width_cm=4, photos_qty=1, vat_rate=Decimal("0.07"), changed_at=TS),
        Row(material_id="p2", category_code=None, weight_g=None, length_cm=None, height_cm=3, width_cm=4, photos_qty=None, vat_rate=Decimal("0.19"), changed_at=TS),
        Row(material_id="p3", category_code="livros", weight_g=1, length_cm=1, height_cm=1, width_cm=1, photos_qty=1, vat_rate=Decimal("0.10"), changed_at=TS),
    ])
    expect("product run 1", run("product", build_product(mat, cat), ["product_id"]),
           {"inserted": 2, "updated": 0, "deleted": 0, "quarantined": 1})
    expect("product rerun is a no-op", run("product", build_product(mat, cat), ["product_id"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 1})
    got = {r.product_id: (r.category_en, r.volume_cm3) for r in read("product").collect()}
    expect("product category + volume", got, {"p1": ("books", 24), "p2": ("unknown", None)})
    reasons = [r._reason for r in read("_quarantine_product").select("_reason").distinct().collect()]
    expect("product quarantine reasons", reasons, ["check vat_rate_valid failed"])


def test_seller():
    scratch_table("seller")
    geo = read("geography")
    src = spark.createDataFrame([
        Row(vendor_id="s1", postal_code="80331", city="Muenchen", region_code="BY", changed_at=TS),
        Row(vendor_id="s2", postal_code="00000", city="Nowhere", region_code="BY", changed_at=TS),
    ])
    expect("seller run 1", run("seller", build_seller(src, geo), ["seller_id"]),
           {"inserted": 1, "updated": 0, "deleted": 0, "quarantined": 1})
    expect("seller rerun is a no-op", run("seller", build_seller(src, geo), ["seller_id"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 1})

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def df_of(rows, ddl):
    return spark.createDataFrame(rows, ddl)


HEADER = ("order_id string, customer_id string, order_status string, purchase_ts timestamp, approved_ts timestamp, "
          "carrier_handover_ts timestamp, delivered_ts timestamp, estimated_delivery_date date, warehouse_code string, "
          "currency string, changed_at timestamp")
ITEM = ("order_id string, item_no int, material_id string, vendor_id string, shipping_limit_ts timestamp, "
        "net_price decimal(12,2), freight decimal(12,2), vat_rate decimal(4,2), changed_at timestamp")
WMS = ("event_id string, event_type string, event_ts timestamp, warehouse_code string, order_id string, item_no int, "
       "material_id string, quantity int, reason_code string, event_date date, _landed_at timestamp")
D = dt.date(2025, 1, 1)


def test_orders():
    for t in ("sales_order", "order_line", "payment"):
        scratch_table(t)
    customer = df_of([("c2",)], "customer_id string")
    warehouse = df_of([("HAM",), ("DOR",), ("MUC",)], "warehouse_code string")
    product, seller = df_of([("p1",)], "product_id string"), df_of([("s1",)], "seller_id string")
    hdr = [("o1", "c2", "approved", TS, TS, None, None, D, "HAM", "EUR", TS),
           ("o2", "cX", "approved", TS, TS, None, None, D, "HAM", "EUR", TS)]
    expect("sales_order run 1", run("sales_order", build_sales_order(df_of(hdr, HEADER), customer, warehouse), ["order_id"]),
           {"inserted": 1, "updated": 0, "deleted": 0, "quarantined": 1})
    expect("sales_order rerun is a no-op", run("sales_order", build_sales_order(df_of(hdr, HEADER), customer, warehouse), ["order_id"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 1})
    later = [("o1", "c2", "delivered", TS, TS, TS, TS, D, "HAM", "EUR", TS), hdr[1]]
    expect("later milestone updates the order", run("sales_order", build_sales_order(df_of(later, HEADER), customer, warehouse), ["order_id"]),
           {"inserted": 0, "updated": 1, "deleted": 0, "quarantined": 1})
    expect("order status after update", [(r.order_id, r.order_status) for r in read("sales_order").collect()], [("o1", "delivered")])
    so = read("sales_order")
    items = [("o1", 1, "p1", "s1", TS, Decimal("10.00"), Decimal("4.50"), Decimal("0.19"), TS),
             ("o1", 2, "p1", "s1", TS, Decimal("9.99"), Decimal("0.00"), Decimal("0.07"), TS),
             ("o1", 3, "p1", "s1", TS, Decimal("-1.00"), Decimal("0.00"), Decimal("0.19"), TS),
             ("o2", 1, "p1", "s1", TS, Decimal("5.00"), Decimal("1.00"), Decimal("0.19"), TS)]
    expect("order_line run 1", run("order_line", build_order_line(df_of(items, ITEM), so, product, seller), ["order_id", "item_no"]),
           {"inserted": 2, "updated": 0, "deleted": 0, "quarantined": 2})
    expect("order_line rerun is a no-op", run("order_line", build_order_line(df_of(items, ITEM), so, product, seller), ["order_id", "item_no"]),
           {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 2})
    amounts = {r.item_no: (r.net_amount, r.vat_amount, r.gross_amount) for r in read("order_line").collect()}
    expect("net / VAT / gross", amounts, {1: (Decimal("10.00"), Decimal("1.90"), Decimal("11.90")),
                                          2: (Decimal("9.99"), Decimal("0.70"), Decimal("10.69"))})
    reasons = sorted(r._reason for r in read("_quarantine_order_line").select("_reason").distinct().collect())
    expect("order_line quarantine reasons", reasons, ["check amounts_non_negative failed", "check fk_order_id failed"])
    pay = df_of([("o1", 1, "credit_card", 1, Decimal("26.59"), TS), ("o2", 1, "sepa_debit", 1, Decimal("6.95"), TS)],
                "order_id string, payment_seq int, payment_type string, installments int, amount decimal(12,2), changed_at timestamp")
    expect("payment run 1", run("payment", build_payment(pay, so), ["order_id", "payment_seq"]),
           {"inserted": 1, "updated": 0, "deleted": 0, "quarantined": 1})


def inc(name, src_and_checks, now):
    src, checks = src_and_checks
    return incremental_apply(src, checks, f"{SCRATCH}/{name}", f"{SCRATCH}/_quarantine_{name}", ["event_id"],
                             ["event_id", "event_date"], ctx.run_id, now, schema_from=ctx.silver_path(name))


def test_events():
    scratch_table("wms_movement")
    now = dt.datetime(2025, 1, 2, 12, 0)
    h = lambda n: now - dt.timedelta(hours=n)
    warehouse = df_of([("HAM",)], "warehouse_code string")
    rows = [("e1", "PICK", TS, "HAM", "o1", 1, "p1", 1, None, D, h(3)),
            ("e1", "PICK", TS, "HAM", "o1", 1, "p1", 1, None, D, h(3)),        # duplicate delivery
            ("e2", "GOODS_RECEIPT", TS, "HAM", None, None, "p1", 5, None, D, h(3)),
            ("e3", "PACK", TS, "HAM", "o1", 1, "p1", 1, None, D, h(3)),
            ("e4", "BOGUS", TS, "HAM", "o1", 1, "p1", 1, None, D, h(3)),       # unknown type -> quarantine
            ("e5", "PICK", TS, "HAM", "o9", 1, "p9", 1, None, D, h(1)),        # product not in Silver yet -> defer
            ("e6", "PICK", TS, "HAM", "o9", 1, "p9", 1, None, D, h(25))]       # ... for over 24 h -> quarantine
    src = df_of(rows, WMS)
    product = df_of([("p1",)], "product_id string")
    m = inc("wms_movement", build_wms_movement(src, product, warehouse), now)
    expect("wms run 1", {k: m[k] for k in ("rows_in", "inserted", "deferred", "quarantined")},
           {"rows_in": 7, "inserted": 3, "deferred": 1, "quarantined": 2})
    expect("watermark stays at the deferred event", m["watermark"], h(1))
    signs = {r.event_id: r.quantity_signed for r in read("wms_movement").collect()}
    expect("quantity_signed", signs, {"e1": -1, "e2": 5, "e3": 0})
    m = inc("wms_movement", build_wms_movement(src, product, warehouse), now)
    expect("wms rerun inserts nothing", (m["inserted"], m["deferred"]), (0, 1))
    expect("quarantine is not duplicated", read("_quarantine_wms_movement").count(), 2)
    product = df_of([("p1",), ("p9",)], "product_id string")
    m = inc("wms_movement", build_wms_movement(src, product, warehouse), now)
    expect("deferred event loads once its product exists", (m["inserted"], m["deferred"], m["watermark"]), (2, 0, h(1)))


def test_landed_after():
    """A late-delivered event (old enqueue time) that lands now is read; the watermark uses landing time."""
    path = f"{SCRATCH}/bronze_events"
    old = dt.datetime(2020, 1, 1)
    df_of([("late", old)], "event_id string, _ingested_at timestamp").write.format("delta").save(path)
    src = spark.read.format("delta").load(path)
    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    got = [r.event_id for r in landed_after(src, now - dt.timedelta(minutes=5)).collect()]
    expect("late-delivered event is read by landing time", got, ["late"])
    expect("landing time comes from the data file, not _ingested_at",
           landed_after(src, None).first()[TS_COL] > old, True)
    expect("rows that landed before the watermark are skipped",
           landed_after(src, now + dt.timedelta(hours=1)).count(), 0)


def gold_run(name, src_and_checks, key, sk):
    src, checks = src_and_checks
    schema = spark.read.format("delta").load(ctx.gold_path(name)).schema
    src = src.withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(ctx.run_id))
    good, bad = conform(src, schema, table_constraints(ctx.gold_path(name)), checks)
    ins, upd, dele = sync(good, f"{SCRATCH}/{name}", key, protect=f"t.`{sk}` = -1")
    return {"inserted": ins, "updated": upd, "deleted": dele, "quarantined": bad.count()}


GEO = "postal_code string, city string, region_code string, region_name string, macro_region string, lat double, lon double"


def test_gold_scd1():
    scratch_table("dim_geography", "gold")
    rows = [("10115", "Berlin", "BE", "Berlin", "Ost", 52.5, 13.4), ("80331", "Muenchen", "BY", "Bayern", "Sued", 48.1, 11.6)]
    run_ = lambda r: gold_run("dim_geography", build_dim_geography(df_of(r, GEO)), ["postal_code"], "geography_key")
    expect("dim_geography run 1", run_(rows), {"inserted": 2, "updated": 0, "deleted": 0, "quarantined": 0})
    expect("dim_geography rerun is a no-op", run_(rows), {"inserted": 0, "updated": 0, "deleted": 0, "quarantined": 0})
    expect("dim_geography change + delete", run_([("10115", "Berlin-Mitte", "BE", "Berlin", "Ost", 52.5, 13.4)]),
           {"inserted": 0, "updated": 1, "deleted": 1, "quarantined": 0})
    keys = {r.postal_code: r.geography_key for r in read("dim_geography").collect()}
    expect("unknown member kept", keys.get("unknown"), -1)
    expect("surrogate key = xxhash64(postal_code)", keys["10115"],
           spark.range(1).select(F.xxhash64(F.lit("10115"))).first()[0])


CUST = "customer_id string, customer_pseudo_id string, postal_code string, city string, region_code string, first_seen_at timestamp"


def test_gold_scd2():
    scratch_table("dim_customer", "gold")
    geo = read("dim_geography")  # from test_gold_scd1: 10115 (Berlin-Mitte) + unknown
    t1, t2, t3 = dt.datetime(2025, 1, 1), dt.datetime(2025, 2, 1), dt.datetime(2025, 3, 1)
    path, now = f"{SCRATCH}/dim_customer", dt.datetime(2026, 1, 1)
    apply_ = lambda rows, at=now: scd2_apply(build_dim_customer(df_of(rows, CUST), geo), path, "customer_pseudo_id",
                                             "customer_key", DIM_CUSTOMER_TRACKED, ctx.run_id, at)
    base = [("c1", "P1", "10115", "Berlin", "BE", t1), ("c2", "P1", "80331", "Muenchen", "BY", t2),
            ("c9", "P2", "10115", "Berlin", "BE", t1)]
    expect("scd2 run 1", apply_(base), {"rows_in": 2, "inserted": 2, "changed": 0, "deleted": 0})
    p1 = [r for r in read("dim_customer").collect() if r.customer_pseudo_id == "P1"]
    expect("person = latest record, first order = earliest", (len(p1), p1[0].region_code, str(p1[0].first_order_date),
           p1[0].geography_key, str(p1[0].valid_from)), (1, "BY", "2025-01-01", -1, "1900-01-01 00:00:00"))
    expect("scd2 rerun is a no-op", apply_(base), {"rows_in": 2, "inserted": 0, "changed": 0, "deleted": 0})
    moved = base + [("c3", "P1", "10115", "Berlin", "BE", t3)]
    expect("new location = one new version", apply_(moved), {"rows_in": 2, "inserted": 0, "changed": 1, "deleted": 0})
    p1 = sorted((r for r in read("dim_customer").collect() if r.customer_pseudo_id == "P1"), key=lambda r: r.valid_from)
    expect("versions: old closed at the change time, new current", [(r.is_current, str(r.valid_from), str(r.valid_to)) for r in p1],
           [(False, "1900-01-01 00:00:00", "2025-03-01 00:00:00"), (True, "2025-03-01 00:00:00", "9999-12-31 00:00:00")])
    expect("version keys differ", p1[0].customer_key != p1[1].customer_key, True)
    corrected = moved[:2] + [("c9", "P2", "80331", "Muenchen", "BY", t1), moved[3]]
    expect("in-place correction", apply_(corrected), {"rows_in": 2, "inserted": 0, "changed": 1, "deleted": 0})
    p2 = sorted((r for r in read("dim_customer").collect() if r.customer_pseudo_id == "P2"), key=lambda r: r.valid_from)
    expect("correction starts at the business time when later than the current version",
           str(p2[1].valid_from), "2025-01-01 00:00:00")
    again = moved[:2] + [("c9", "P2", "10115", "Berlin", "BE", t1), moved[3]]
    apply_(again)
    p2 = sorted((r for r in read("dim_customer").collect() if r.customer_pseudo_id == "P2"), key=lambda r: r.valid_from)
    expect("second correction at the same business time starts at the run time", str(p2[-1].valid_from), "2026-01-01 00:00:00")
    expect("one current row per person", read("dim_customer").filter("is_current AND customer_key <> -1")
           .groupBy("customer_pseudo_id").count().filter("count <> 1").count(), 0)
    expect("person deleted at the source: all versions removed", apply_([moved[3], moved[0], moved[1]])["deleted"], 1)
    expect("unknown member kept", read("dim_customer").filter("customer_key = -1 AND is_current").count(), 1)


def test_gold_facts():
    t = lambda d, h=12: dt.datetime(2025, 5, d, h, 0)
    dim_c = df_of([(-1, "unknown", dt.datetime(1900, 1, 1), dt.datetime(9999, 12, 31)),
                   (11, "P1", dt.datetime(1900, 1, 1), t(10)), (12, "P1", t(10), dt.datetime(9999, 12, 31))],
                  "customer_key bigint, customer_pseudo_id string, valid_from timestamp, valid_to timestamp")
    orders = df_of([("o1", t(5)), ("o2", t(15)), ("o3", t(15))], "order_id string, purchase_ts timestamp")
    orders = orders.join(df_of([("o1", "P1"), ("o2", "P1"), ("o3", "PX")], "order_id string, customer_pseudo_id string"), "order_id")
    got = {r.order_id: r.customer_key for r in scd2_key(orders, dim_c, "customer_pseudo_id", "customer_pseudo_id",
                                                        "customer_key", "purchase_ts", "customer_key").collect()}
    expect("SCD2 key = version valid at purchase_ts, else -1", got, {"o1": 11, "o2": 12, "o3": -1})
    expect("date / time keys", spark.range(1).select(date_key(F.lit(t(5, 9))), time_key(F.lit(dt.datetime(2025, 5, 5, 9, 7))),
                                                     date_key(F.lit(None).cast("timestamp"))).first()[:], (20250505, 907, -1))

    base = df_of([("o1", t(1), "delivered", t(1, 13), t(2), t(4), dt.date(2025, 5, 4), 5, 6, 7),
                  ("o2", t(1), "shipped", t(1, 13), t(2), None, dt.date(2025, 5, 9), 5, 6, 7),
                  ("o3", t(1), "approved", t(1, 13), None, None, dt.date(2025, 5, 9), 5, 6, 7),
                  ("o4", t(1), "canceled", None, None, None, dt.date(2025, 5, 9), 5, 6, 7)],
                 "order_id string, purchase_ts timestamp, order_status string, approved_ts timestamp, carrier_handover_ts timestamp, "
                 "delivered_ts timestamp, estimated_delivery_date date, customer_key bigint, warehouse_key bigint, ship_to_geography_key bigint")
    lines = df_of([("o1", 1), ("o1", 2), ("o2", 1), ("o3", 1), ("o4", 1)], "order_id string, item_no int")
    mv = df_of([("o1", 1, "PICK", t(1, 15)), ("o1", 2, "PICK", t(1, 16)), ("o1", 1, "PACK", t(1, 17)), ("o1", 2, "PACK", t(1, 17)),
                ("o1", 1, "SHIP", t(2)), ("o1", 2, "SHIP", t(2)), ("o2", 1, "PICK", t(1, 15)), ("o2", 1, "SHIP", t(2)),
                ("o3", 1, "PICK", t(1, 15))], "order_id string, item_no int, event_type string, event_ts timestamp")
    se = df_of([("o1", "DHL", "LABEL_CREATED", t(2)), ("o1", "DHL", "PICKED_UP", t(2)), ("o1", "DHL", "DELIVERED", t(4)),
                ("o2", "DPD", "PICKED_UP", t(2))], "order_id string, carrier_code string, status string, event_ts timestamp")
    carriers = df_of([(-1, "unknown"), (101, "DHL"), (102, "DPD")], "carrier_key bigint, carrier_code string")
    fd, _ = build_fact_delivery(base, lines, mv, se, carriers)
    rows = {r.order_id: r for r in fd.collect()}
    expect("delivery status per milestone", {k: r.delivery_status for k, r in rows.items()},
           {"o1": "delivered", "o2": "shipped", "o3": "picked", "o4": "canceled"})
    expect("carrier -1 until handover", {k: r.carrier_key for k, r in rows.items()}, {"o1": 101, "o2": 102, "o3": -1, "o4": -1})
    o1 = rows["o1"]
    expect("o1 OTIF (delivered on promised day, all items shipped)", (o1.is_on_time, o1.is_in_full, o1.is_otif, o1.items_shipped,
                                                                       o1.delivered_date_key), (True, True, True, 2, 20250504))
    expect("o1 pick-to-ship hours from first pick", o1.pick_to_ship_hours, 21.0)
    expect("o2 not delivered: on-time unknown", (rows["o2"].is_on_time, rows["o2"].is_in_full, rows["o2"].delivered_date_key),
           (None, True, -1))
    base5 = base.filter("order_id = 'o1'").withColumn("order_id", F.lit("o5"))
    fd5, _ = build_fact_delivery(base5, df_of([("o5", 1)], "order_id string, item_no int"), mv.filter("false"), se.filter("false"), carriers)
    r5 = fd5.first()
    expect("handed over but no SHIP events: in-full unknown, not false", (r5.delivery_status, r5.is_in_full, r5.is_otif),
           ("delivered", None, None))

    prod = df_of([(-1, "unknown", dt.datetime(1900, 1, 1), dt.datetime(9999, 12, 31)), (21, "p1", dt.datetime(1900, 1, 1),
                  dt.datetime(9999, 12, 31))], "product_key bigint, product_id string, valid_from timestamp, valid_to timestamp")
    wh = df_of([(-1, "unknown"), (31, "HAM")], "warehouse_key bigint, warehouse_code string")
    d1, d2 = dt.date(2025, 5, 1), dt.date(2025, 5, 3)
    smv = df_of([("HAM", "p1", "GOODS_RECEIPT", 6, d1), ("HAM", "p1", "PICK", -1, d1), ("HAM", "p1", "PACK", 0, d1),
                 ("HAM", "p1", "PICK", -2, d2), ("HAM", "p1", "RETURN_RECEIPT", 1, d2), ("HAM", "p9", "GOODS_RECEIPT", 6, d1)],
                "warehouse_code string, product_id string, event_type string, quantity_signed int, event_date date")
    snap, checks = build_fact_stock_snapshot(smv, prod, wh)
    got = sorted((r.snapshot_date_key, r.product_key, r.on_hand_qty, r.receipts_qty, r.issues_qty, r.returns_qty)
                 for r in snap.collect())
    expect("stock snapshot: end-of-day balance carried over", got,
           [(20250501, -1, 6, 6, 0, 0), (20250501, 21, 5, 6, 1, 0), (20250503, 21, 4, 0, 2, 1)])
    expect("unknown product is quarantined in the snapshot",
           snap.select(*[c.alias(n) for n, c in checks.items()]).filter("NOT fk_product_key").count(), 1)


def test_review_enrichment():
    import threading

    cache = f"{SCRATCH}/_llm_cache"
    calls, lock = [], threading.Lock()

    def fake(text):
        with lock:
            calls.append(text)
        if "boom" in text:
            raise RuntimeError("API down")
        if "weird" in text:
            return {"language": "pt-BR", "comment_en": "odd", "sentiment_score": 7, "topic": "aliens"}
        return {"language": "pt", "comment_en": "Arrived late", "sentiment_label": "negative", "sentiment_score": -0.8,
                "topic": "delivery"}

    rv = df_of([("r1", "o1", 1, "Atraso", "chegou tarde", TS), ("r2", "o2", 1, "Atraso", "chegou tarde", TS),
                ("r3", "o3", 5, None, None, TS), ("r6", "o6", 5, "  ", "\n", TS), ("r4", "o4", 2, None, "boom", TS), ("r5", "o5", 4, None, "weird", TS)],
               "review_id string, order_id string, score tinyint, title string, message string, created_ts timestamp")
    df, stats = enrich_reviews(rv, cache, fake, "m1", max_new=10, workers=2)
    expect("first run: one call per distinct text, failure counted",
           (stats["texts_needing_llm"], stats["called"], stats["enriched_now"], stats["failed"], len(calls)), (3, 3, 2, 1, 3))
    rows = {r.review_id: r for r in df.collect()}
    expect("same text shares one enrichment", (rows["r1"].topic, rows["r2"].topic, rows["r1"].llm_text_hash == rows["r2"].llm_text_hash),
           ("delivery", "delivery", True))
    expect("empty review: no LLM, has_comment false", (rows["r3"].has_comment, rows["r3"].llm_text_hash, rows["r3"].topic), (False, None, None))
    expect("failed call loads unenriched", (rows["r4"].has_comment, rows["r4"].sentiment_label), (True, None))
    expect("first LLM error kept for the run log", stats["first_error"], "RuntimeError: API down")
    expect("answer validated (clamp, label from score, unknown topic, 2-letter language)",
           (rows["r5"].sentiment_score, rows["r5"].sentiment_label, rows["r5"].topic, rows["r5"].language), (1.0, "positive", "other", "pt"))
    calls.clear()
    df, stats = enrich_reviews(rv, cache, fake, "m1", max_new=10, workers=2)
    expect("second run: only the failed text is retried", (len(calls), stats["called"], stats["still_pending"]), (1, 1, 1))
    _, stats = enrich_reviews(rv, cache, None, "m1")
    expect("no LLM configured: nothing called, rows still load", (stats["called"], stats["enriched_now"]), (0, 0))
    base = df_of([("o1", 11, 21)], "order_id string, customer_key bigint, warehouse_key bigint")
    fr, _ = build_fact_review(df.filter("review_id IN ('r1', 'r3')"), base)
    got = {r.review_id: (r.customer_key, r.warehouse_key, r.review_date_key) for r in fr.collect()}
    expect("fact_review keys (-1 when the order is unknown)", got, {"r1": (11, 21, 20250101), "r3": (-1, -1, 20250101)})
    expect("no free text in fact_review", "comment_en" in fr.columns, False)


def test_last_watermark():
    path = f"{SCRATCH}/run_log"
    rl_schema = spark.read.format("delta").load(ctx.run_log).schema
    t = lambda m: dt.datetime(2025, 1, 1, 12, m)
    rows = [("r1", "silver.x", "nb", "feat", t(0), t(1), "succeeded", 1, 1, 0, "2025-01-01T12:30:00", None),
            ("r2", "silver.x", "nb", "feat", t(2), t(3), "succeeded", 1, 1, 0, "2025-01-01T12:20:00", None),
            ("r3", "silver.x", "nb", "feat", t(4), t(5), "failed", None, None, None, "2025-01-01T13:00:00", "x")]
    spark.createDataFrame(rows, rl_schema).write.format("delta").save(path)
    expect("watermark = latest succeeded run, not the max", last_watermark(path, "silver.x"), dt.datetime(2025, 1, 1, 12, 20))
    expect("no watermark for a new table", last_watermark(path, "silver.y"), None)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

TESTS = [test_geography, test_customer, test_product, test_seller, test_orders, test_events, test_landed_after,
         test_last_watermark, test_gold_scd1, test_gold_scd2, test_gold_facts, test_review_enrichment]
started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
try:
    for test in TESTS:
        current = test.__name__
        test()
except Exception as e:
    # the failure is also written to ops.run_log (target selftest), readable without the Spark logs
    log_run(ctx, "selftest", started, "failed", len(checks_run), None, None, error=f"{current}: {type(e).__name__}: {e}"[:2000])
    raise
finally:
    notebookutils.fs.rm(SCRATCH, True)
log_run(ctx, "selftest", started, "succeeded", len(checks_run), len(checks_run), 0)
print(f"selftest passed: {len(checks_run)} checks")
for c in checks_run:
    print("  ok", c)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
