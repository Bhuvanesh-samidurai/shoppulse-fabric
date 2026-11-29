# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

get_ipython().run_line_magic("run", "nb_silver_lib")  # same as %run; keeps the file valid Python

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


def scratch_table(name):
    """Empty scratch copy of silver.<name>: same schema; CHECK constraints come from the real table."""
    path = f"{SCRATCH}/{name}"
    spark.createDataFrame([], spark.read.format("delta").load(ctx.silver_path(name)).schema) \
        .write.format("delta").save(path)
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

try:
    test_geography()
    test_customer()
    test_product()
    test_seller()
finally:
    notebookutils.fs.rm(SCRATCH, True)
print(f"selftest passed: {len(checks_run)} checks")
for c in checks_run:
    print("  ok", c)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
