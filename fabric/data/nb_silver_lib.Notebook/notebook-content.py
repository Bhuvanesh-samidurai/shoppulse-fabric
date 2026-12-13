# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_silver_lib (owner: DE1, issue #35)
# Shared helpers for the Silver loads. Included with `%run nb_silver_lib`; it writes nothing on its own.
# - conform(): cast to the target table's schema (from the contract, created by nb_ddl_30_silver) and split
#   rows into good / bad. Bad = NULL in a NOT NULL column, a failed Delta CHECK constraint of the table,
#   or a failed extra check (e.g. a foreign key). Bad rows carry `_reason`.
# - sync(): one MERGE on the business key. Inserts new keys, updates a row only when a value differs,
#   deletes keys no longer in the source (the Bronze mirror is the full state; covers GDPR deletes).
#   Re-running with unchanged input changes nothing.
# - load_table(): conform + quarantine + sync + one ops.run_log row per target table.
# - build_*(): pure DataFrame transforms per Silver table (also used by nb_silver_selftest).
import datetime as dt
import uuid

import notebookutils
from delta.tables import DeltaTable
from pyspark.sql import functions as F

# Bundesland (ISO 3166-2:DE suffix) -> macro region. Same as generator/geography.py (tested).
MACRO_REGION = {
    "SH": "Nord", "HH": "Nord", "HB": "Nord", "NI": "Nord", "MV": "Nord",
    "BE": "Ost", "BB": "Ost", "SN": "Ost", "ST": "Ost", "TH": "Ost",
    "NW": "West", "HE": "West", "RP": "West", "SL": "West",
    "BW": "Sued", "BY": "Sued",
}
TECH_COLS = ("_updated_at", "_run_id")
NONPROD_ENVS = ("feat", "dev")
SALT_SECRET = "pseudo-salt"


class Ctx:
    """Run context: run id, environment and OneLake roots of the lakehouses in this workspace."""

    def __init__(self, notebook, prefix):
        self.notebook = notebook
        self.run_id = f"{prefix}-" + dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
        self.env = notebookutils.variableLibrary.get("$(/**/vl_shoppulse/env_name)")
        ws = notebookutils.runtime.context["currentWorkspaceId"]
        root = lambda lh: f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lh)['id']}"
        self.bronze, self.silver, self.gold = root("lh_bronze"), root("lh_silver"), root("lh_gold")
        self.run_log = self.silver + "/Tables/ops/run_log"

    def bronze_table(self, name):
        return spark.read.format("delta").load(f"{self.bronze}/Tables/dbo/{name}")

    def silver_path(self, name):
        return f"{self.silver}/Tables/dbo/{name}"

    def gold_path(self, name):
        return f"{self.gold}/Tables/dbo/{name}"

    def path(self, layer, name):
        return {"silver": self.silver_path, "gold": self.gold_path}[layer](name)

    def table(self, layer, name):
        return spark.read.format("delta").load(self.path(layer, name))


def var(name):
    """vl_shoppulse variable, or None if the library has no such variable."""
    try:
        return notebookutils.variableLibrary.get(f"$(/**/vl_shoppulse/{name})")
    except Exception:  # noqa: BLE001 - a variable that does not exist yet
        return None


def secret(name):
    """Key Vault secret `name` from vl_shoppulse key_vault_uri, read as the identity running the notebook."""
    kv = var("key_vault_uri")
    if not kv:
        raise RuntimeError("vl_shoppulse has no key_vault_uri (#34)")
    return notebookutils.credentials.getSecret(kv, name)


def pseudo_salt(ctx):
    """Salt for customer_pseudo_id: Key Vault secret named by vl_shoppulse salt_secret (#34).
    Feature/Dev fall back to a fixed placeholder while the vault is not set up yet (5% synthetic sample only);
    Test/Prod fail. Switching from the placeholder to the vault salt changes every pseudonym once."""
    name = var("salt_secret") or SALT_SECRET
    try:
        return secret(name)
    except Exception as e:  # missing vault, secret or permission
        if ctx.env in NONPROD_ENVS:
            print(f"WARNING: salt '{name}' not readable ({type(e).__name__}); non-prod placeholder salt in env '{ctx.env}' (#34)")
            return "shoppulse-nonprod-placeholder-salt"
        raise RuntimeError(f"No pseudonymisation salt for env '{ctx.env}' (Key Vault secret '{name}', #34)") from e

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def table_constraints(path):
    """Delta CHECK constraints of a table, {name: sql expression}."""
    props = DeltaTable.forPath(spark, path).detail().first()["properties"] or {}
    return {k.split(".", 2)[2]: v for k, v in props.items() if k.startswith("delta.constraints.")}


def conform(df, schema, constraints, checks=None, keep=()):
    """Cast df to schema and split it. Returns (good, bad); bad has an extra `_reason` column.
    `constraints` are SQL strings on the cast columns; `checks` are boolean Columns on df (e.g. FK flags).
    `keep` columns of df are passed through unchanged (the caller drops them before writing)."""
    checks = checks or {}
    cast = [F.col(f.name).cast(f.dataType).alias(f.name) for f in schema]
    flags = [F.coalesce(c, F.lit(False)).alias(f"_chk_{n}") for n, c in checks.items()]
    df = df.select(*cast, *[F.col(k) for k in keep], *flags)
    reasons = [F.when(F.col(f.name).isNull(), F.lit(f"{f.name} is NULL")) for f in schema if not f.nullable]
    reasons += [F.when(~F.coalesce(F.expr(e), F.lit(False)), F.lit(f"check {n} failed")) for n, e in constraints.items()]
    reasons += [F.when(~F.col(f"_chk_{n}"), F.lit(f"check {n} failed")) for n in checks]
    df = df.withColumn("_reason", F.concat_ws("; ", *reasons)).drop(*[f"_chk_{n}" for n in checks])
    return df.filter(F.col("_reason") == "").drop("_reason"), df.filter(F.col("_reason") != "")


def sync(good, path, key, protect=None):
    """MERGE good into path: insert new, update changed, delete missing. Returns (inserted, updated, deleted).
    `protect`: SQL condition on t for rows that are never deleted (Gold: the -1 unknown member)."""
    good = good.dropDuplicates(key)
    compare = [c for c in good.columns if c not in key and c not in TECH_COLS]
    changed = " OR ".join(f"NOT (t.`{c}` <=> s.`{c}`)" for c in compare) or "false"
    on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in key)
    target = DeltaTable.forPath(spark, path)
    before = target.history(1).select("version").first()[0]
    (target.alias("t").merge(good.alias("s"), on)
        .whenMatchedUpdateAll(condition=changed)
        .whenNotMatchedInsertAll()
        .whenNotMatchedBySourceDelete(condition=f"NOT ({protect})" if protect else None)
        .execute())
    last = target.history(1).select("version", "operation", "operationMetrics").first()
    if last["version"] == before:  # a MERGE that changes nothing makes no commit on this runtime
        return 0, 0, 0
    m = last["operationMetrics"] or {}
    return tuple(int(m.get(k, 0)) for k in ("numTargetRowsInserted", "numTargetRowsUpdated", "numTargetRowsDeleted"))


def apply(src, checks, target_path, quarantine_path, key, run_id, protect=None):
    """conform + quarantine + sync for one table. Returns a metrics dict."""
    schema = spark.read.format("delta").load(target_path).schema
    src = src.withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(run_id))
    good, bad = conform(src, schema, table_constraints(target_path), checks)
    good = good.cache()
    n_in, n_bad = src.count(), bad.count()
    if n_bad:
        bad.write.format("delta").mode("append").option("mergeSchema", "true").save(quarantine_path)
    ins, upd, dele = sync(good, target_path, key, protect)
    good.unpersist()
    return {"rows_in": n_in, "quarantined": n_bad, "inserted": ins, "updated": upd, "deleted": dele}


def log_run(ctx, table, started, status, rows_in=None, rows_out=None, rows_q=None, error=None, watermark=None):
    row = [(ctx.run_id, table, ctx.notebook, ctx.env, started, dt.datetime.now(dt.UTC).replace(tzinfo=None),
            status, rows_in, rows_out, rows_q, watermark, error)]
    spark.createDataFrame(row, spark.read.format("delta").load(ctx.run_log).schema) \
        .write.format("delta").mode("append").save(ctx.run_log)


def load_table(ctx, table, build, key, layer="silver", protect=None):
    """Load <layer>.<table>: build() returns (source DataFrame, extra checks)."""
    started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    try:
        src, checks = build()
        m = apply(src, checks, ctx.path(layer, table), ctx.path(layer, f"_quarantine_{table}"), key, ctx.run_id, protect)
        log_run(ctx, f"{layer}.{table}", started, "succeeded", m["rows_in"], m["inserted"] + m["updated"], m["quarantined"])
        return {"table": f"{layer}.{table}", **m}
    except Exception as e:
        log_run(ctx, f"{layer}.{table}", started, "failed", error=str(e)[:2000])
        raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Incremental, insert-only loads for immutable events (#36).
# - Reads Bronze rows that LANDED in the table after the watermark of the last succeeded run minus OVERLAP.
#   Landing time = modification time of the Delta data file holding the row (_metadata.file_modification_time).
#   Not _ingested_at: that is the Eventstream enqueue time, and events held by a paused destination arrive
#   hours later with their old enqueue time, behind the watermark. (Bronze is insert-only, so a row's file
#   is written when the row arrives; a weekly OPTIMIZE rewrites files, which only causes harmless re-reads.)
# - Inserts keys not yet in Silver (events never change; a replayed or overlapping event is a no-op).
# - A row that fails ONLY foreign-key checks (its order or product is not in Silver yet) is deferred: not
#   quarantined, and the watermark stays at or before it, so the next run reads it again. After DEFER_FOR it
#   is quarantined like any other bad row.
OVERLAP = dt.timedelta(minutes=10)
DEFER_FOR = dt.timedelta(hours=24)
TS_COL = "_landed_at"


def landed_after(df, wm):
    """Add _landed_at (data file modification time) and keep rows that landed after wm - OVERLAP (all if no wm)."""
    df = df.select("*", F.col("_metadata.file_modification_time").alias(TS_COL))
    return df.filter(F.col(TS_COL) > F.lit(wm - OVERLAP)) if wm else df


def last_watermark(run_log_path, table):
    """Watermark of the most recent succeeded run for table (not the max: a deferral may move it back)."""
    row = (spark.read.format("delta").load(run_log_path)
           .filter((F.col("target_table") == table) & (F.col("status") == "succeeded") & F.col("watermark").isNotNull())
           .orderBy(F.col("ended_at").desc()).select("watermark").first())
    return dt.datetime.fromisoformat(row[0]) if row else None


def _insert_new(df, path, merge_on):
    """Insert rows whose key is not in path (creates path if missing). Returns rows inserted."""
    if not DeltaTable.isDeltaTable(spark, path):
        df.write.format("delta").save(path)
        return spark.read.format("delta").load(path).count()
    target = DeltaTable.forPath(spark, path)
    before = target.history(1).select("version").first()[0]
    on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in merge_on)
    target.alias("t").merge(df.alias("s"), on).whenNotMatchedInsertAll().execute()
    last = target.history(1).select("version", "operationMetrics").first()
    return 0 if last["version"] == before else int((last["operationMetrics"] or {}).get("numTargetRowsInserted", 0))


def incremental_apply(src, checks, target_path, quarantine_path, key, merge_on, run_id, now, schema_from=None):
    """conform + defer/quarantine + insert-only MERGE. Returns metrics incl. the new watermark (datetime or None).
    Schema and CHECK constraints come from schema_from (default: the target; the selftest passes the real table)."""
    schema_from = schema_from or target_path
    schema = spark.read.format("delta").load(schema_from).schema
    src = src.withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(run_id)).cache()
    good, bad = conform(src, schema, table_constraints(schema_from), checks, keep=(TS_COL,))
    fk_only = F.forall(F.split("_reason", "; "), lambda r: r.startswith("check fk_"))
    bad = bad.withColumn("_defer", fk_only & (F.col(TS_COL) > F.lit(now - DEFER_FOR))).cache()
    deferred, quarantined = bad.filter("_defer"), bad.filter("NOT _defer").drop("_defer")
    n_in, n_def, n_q = src.count(), deferred.count(), quarantined.count()
    max_ts = src.agg(F.max(TS_COL)).first()[0]
    min_def = deferred.agg(F.min(TS_COL)).first()[0]
    if n_q:
        _insert_new(quarantined.dropDuplicates(key), quarantine_path, key)
    inserted = _insert_new(good.drop(TS_COL).dropDuplicates(key), target_path, merge_on)
    src.unpersist()
    bad.unpersist()
    return {"rows_in": n_in, "inserted": inserted, "deferred": n_def, "quarantined": n_q,
            "watermark": min_def if min_def is not None else max_ts}


def load_incremental(ctx, table, source_table, build, key, merge_on):
    """Load silver.<table> from bronze.<source_table>: build(bronze_slice) returns (DataFrame, checks)."""
    started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    target = f"silver.{table}"
    try:
        wm = last_watermark(ctx.run_log, target)
        df, checks = build(landed_after(ctx.bronze_table(source_table), wm))
        m = incremental_apply(df, checks, ctx.silver_path(table), ctx.silver_path(f"_quarantine_{table}"),
                              key, merge_on, ctx.run_id, started)
        new_wm = m["watermark"] or wm
        log_run(ctx, target, started, "succeeded", m["rows_in"], m["inserted"], m["quarantined"],
                watermark=new_wm.isoformat() if new_wm else None)
        return {"table": target, **m, "watermark": str(new_wm)}
    except Exception as e:
        log_run(ctx, target, started, "failed", error=str(e)[:2000])
        raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Transforms: Bronze DataFrames in, (Silver-shaped DataFrame, extra checks) out.

# WMS event type -> sign of the stock movement (contract: + receipt/return, - pick/adjust down; PACK and SHIP
# move nothing). An unknown type gives a NULL quantity_signed, so the row is quarantined.
MOVEMENT_SIGN = {"GOODS_RECEIPT": 1, "RETURN_RECEIPT": 1, "PICK": -1, "STOCK_ADJUST": -1, "PACK": 0, "SHIP": 0}


def fk(df, checks, name, col, ref, ref_col):
    """Left-join ref keys and add check fk_<name> (df[col] exists in ref[ref_col])."""
    alias = f"_fk_{name}"
    keys = ref.select(F.col(ref_col).alias(alias)).distinct()
    checks[f"fk_{name}"] = F.col(alias).isNotNull()
    return df.join(keys, df[col] == keys[alias], "left")


def _known_postal(df, geography):
    checks = {}
    return fk(df, checks, "postal_code", "postal_code", geography, "postal_code"), checks


def build_geography(ref_geography_de):
    macro = F.create_map(*[F.lit(x) for kv in MACRO_REGION.items() for x in kv])
    return ref_geography_de.withColumn("macro_region", macro[F.col("region_code")]), {}


def build_holiday(ref_holiday_de):
    return ref_holiday_de, {}


def build_customer(shop_customer, geography, salt):
    df = shop_customer.select(
        "customer_id",
        F.sha2(F.concat(F.col("customer_unique_id"), F.lit(salt)), 256).alias("customer_pseudo_id"),
        "postal_code", "city", "region_code",
        F.col("created_at").alias("first_seen_at"))
    return _known_postal(df, geography)


def build_product(shop_material, ref_category_translation):
    cat = ref_category_translation.select("category_code", "category_en", "category_de")
    df = shop_material.join(cat, "category_code", "left").select(
        F.col("material_id").alias("product_id"), "category_code",
        F.coalesce(F.col("category_en"), F.lit("unknown")).alias("category_en"), "category_de",
        "weight_g", (F.col("length_cm") * F.col("height_cm") * F.col("width_cm")).alias("volume_cm3"),
        "vat_rate")
    return df, {}


def build_seller(shop_vendor, geography):
    df = shop_vendor.select(F.col("vendor_id").alias("seller_id"), "postal_code", "city", "region_code")
    return _known_postal(df, geography)


def build_sales_order(header, customer, warehouse):
    df = header.select("order_id", "customer_id", "order_status", "purchase_ts", "approved_ts",
                       "carrier_handover_ts", "delivered_ts", "estimated_delivery_date", "warehouse_code")
    checks = {}
    df = fk(df, checks, "customer_id", "customer_id", customer, "customer_id")
    df = fk(df, checks, "warehouse_code", "warehouse_code", warehouse, "warehouse_code")
    return df, checks


def build_order_line(item, sales_order, product, seller):
    """net = shop net price; vat = round(net x rate, 2); gross = net + vat (so the contract check holds exactly)."""
    net = F.col("net_price").cast("decimal(12,2)")
    vat = F.round(net * F.col("vat_rate"), 2).cast("decimal(12,2)")
    df = item.select("order_id", "item_no", F.col("material_id").alias("product_id"),
                     F.col("vendor_id").alias("seller_id"), "shipping_limit_ts", net.alias("net_amount"), "vat_rate",
                     vat.alias("vat_amount"), (net + vat).cast("decimal(12,2)").alias("gross_amount"),
                     F.col("freight").alias("freight_amount"))
    checks = {}
    df = fk(df, checks, "order_id", "order_id", sales_order, "order_id")
    df = fk(df, checks, "product_id", "product_id", product, "product_id")
    df = fk(df, checks, "seller_id", "seller_id", seller, "seller_id")
    return df, checks


def build_payment(payment, sales_order):
    df = payment.select("order_id", "payment_seq", "payment_type", "installments", "amount")
    checks = {}
    return fk(df, checks, "order_id", "order_id", sales_order, "order_id"), checks


def build_wms_movement(wms_event, product, warehouse):
    sign = F.create_map(*[F.lit(x) for kv in MOVEMENT_SIGN.items() for x in kv])[F.col("event_type")]
    df = wms_event.select("event_id", "event_type", "event_ts", "warehouse_code", "order_id", "item_no",
                          F.col("material_id").alias("product_id"), (F.col("quantity") * sign).alias("quantity_signed"),
                          "reason_code", "event_date", TS_COL)
    checks = {}
    df = fk(df, checks, "product_id", "product_id", product, "product_id")
    df = fk(df, checks, "warehouse_code", "warehouse_code", warehouse, "warehouse_code")
    return df, checks


def build_shipment_event(carrier_event, sales_order, carrier):
    df = carrier_event.select("event_id", "tracking_id", "order_id", "carrier_code", "status", "event_ts",
                              "postal_code", "delay_reason", "event_date", TS_COL)
    checks = {}
    df = fk(df, checks, "order_id", "order_id", sales_order, "order_id")
    df = fk(df, checks, "carrier_code", "carrier_code", carrier, "carrier_code")
    return df, checks

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Gold dimensions (#39).
# - Surrogate keys: xxhash64(business key); SCD2 dims xxhash64(business key, valid_from). -1 = unknown member
#   (seeded by nb_ddl_40_gold, never updated or deleted here).
# - SCD1: compare-MERGE on the business key (sync with protect="t.<key> = -1").
# - SCD2: one staged MERGE. For a business key whose row_hash changed, the staged source holds the new version
#   twice: once with _merge_key = business key (matches the current row -> close it: valid_to = new valid_from,
#   is_current = false) and once with _merge_key = NULL (never matches -> insert the new version). New keys are
#   inserted. valid_from: 1900-01-01 for a key's first version (every fact finds a row); later versions start at
#   the business time of the change (_change_ts) or, for an in-place correction, at the run time.
UNKNOWN_FROM = dt.datetime(1900, 1, 1)
OPEN_END = dt.datetime(9999, 12, 31)


def row_hash(cols):
    return F.sha2(F.concat_ws("||", *[F.coalesce(F.col(c).cast("string"), F.lit("<null>")) for c in cols]), 256)


def with_geography_key(df, dim_geography):
    keys = dim_geography.filter("geography_key <> -1").select(F.col("postal_code").alias("_gk_plz"),
                                                               F.col("geography_key").alias("_gk"))
    return (df.join(keys, df["postal_code"] == keys["_gk_plz"], "left")
              .withColumn("geography_key", F.coalesce(F.col("_gk"), F.lit(-1).cast("bigint"))).drop("_gk_plz", "_gk"))


def scd2_apply(src, target_path, bk, sk, tracked, run_id, now):
    """src: one row per business key with the contract attributes and _change_ts (may be NULL).
    Returns {"rows_in", "inserted" (new keys), "changed" (new versions), "deleted" (keys gone, all versions)}."""
    target = DeltaTable.forPath(spark, target_path)
    schema = target.toDF().schema
    cols = [f.name for f in schema]
    src = src.dropDuplicates([bk]).withColumn("row_hash", row_hash(tracked)).cache()
    cur = (target.toDF().filter(f"is_current AND `{sk}` <> -1")
           .select(bk, F.col("valid_from").alias("_cur_from"), F.col("row_hash").alias("_cur_hash")))
    j = src.join(cur, bk, "left")
    new = j.filter("_cur_hash IS NULL").withColumn("valid_from", F.lit(UNKNOWN_FROM)).withColumn("_chg", F.lit(False))
    later = F.greatest(F.lit(now), F.col("_cur_from") + F.expr("INTERVAL 1 SECOND"))
    chg = (j.filter("_cur_hash IS NOT NULL AND _cur_hash <> row_hash")
             .withColumn("valid_from", F.when(F.col("_change_ts") > F.col("_cur_from"), F.col("_change_ts")).otherwise(later))
             .withColumn("_chg", F.lit(True)))
    versions = (new.unionByName(chg)
                .withColumn(sk, F.xxhash64(F.col(bk), F.col("valid_from")))
                .withColumn("valid_to", F.lit(OPEN_END)).withColumn("is_current", F.lit(True))
                .withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(run_id))
                .select("_chg", *[F.col(c).cast(schema[c].dataType).alias(c) for c in cols])).cache()
    n_new, n_chg = versions.filter("NOT _chg").count(), versions.filter("_chg").count()
    if n_new or n_chg:
        staged = (versions.withColumn("_merge_key", F.lit(None).cast("string"))
                  .unionByName(versions.filter("_chg").withColumn("_merge_key", F.col(bk).cast("string"))))
        (target.alias("t").merge(staged.alias("s"), f"t.`{bk}` = s._merge_key AND t.is_current AND t.`{sk}` <> -1")
            .whenMatchedUpdate(set={"valid_to": "s.valid_from", "is_current": "false",
                                    "_updated_at": "s._updated_at", "_run_id": "s._run_id"})
            .whenNotMatchedInsert(values={c: f"s.`{c}`" for c in cols})
            .execute())
    gone = target.toDF().filter(f"`{sk}` <> -1").select(bk).distinct().join(src.select(bk), bk, "left_anti").count()
    if gone:
        (target.alias("t").merge(src.select(bk).alias("s"), f"t.`{bk}` = s.`{bk}`")
            .whenNotMatchedBySourceDelete(condition=f"t.`{sk}` <> -1").execute())
    n_in = src.count()
    src.unpersist()
    versions.unpersist()
    return {"rows_in": n_in, "inserted": n_new, "changed": n_chg, "deleted": gone}


def load_scd2(ctx, table, build, bk, sk, tracked):
    """Load gold.<table> as SCD2: build() returns the source DataFrame (one row per business key)."""
    started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    try:
        m = scd2_apply(build(), ctx.gold_path(table), bk, sk, tracked, ctx.run_id, started)
        log_run(ctx, f"gold.{table}", started, "succeeded", m["rows_in"], m["inserted"] + m["changed"], 0)
        return {"table": f"gold.{table}", **m}
    except Exception as e:
        log_run(ctx, f"gold.{table}", started, "failed", error=str(e)[:2000])
        raise


def build_dim_geography(geography):
    df = geography.select(F.xxhash64("postal_code").alias("geography_key"), "postal_code", "city", "region_code",
                          "region_name", "macro_region", "lat", "lon")
    return df, {}


def build_dim_seller(seller, dim_geography):
    df = with_geography_key(seller.select(F.xxhash64("seller_id").alias("seller_key"), "seller_id", "postal_code"), dim_geography)
    return df, {}


def build_dim_warehouse(warehouse, dim_geography):
    df = with_geography_key(warehouse.select(F.xxhash64("warehouse_code").alias("warehouse_key"), "warehouse_code",
                                             "warehouse_name", "postal_code"), dim_geography)
    return df, {}


def build_dim_carrier(carrier):
    return carrier.select(F.xxhash64("carrier_code").alias("carrier_key"), "carrier_code", "carrier_name"), {}


DIM_CUSTOMER_TRACKED = ["geography_key", "region_code", "first_order_date"]
DIM_PRODUCT_TRACKED = ["category_en", "category_de", "weight_g", "volume_cm3", "vat_rate"]


def build_dim_customer(customer, dim_geography):
    """One row per person (customer_pseudo_id). Silver has one row per Olist customer_id (one per order):
    the person's latest record gives the location; first_order_date is the earliest record."""
    from pyspark.sql import Window

    w = Window.partitionBy("customer_pseudo_id").orderBy(F.col("first_seen_at").desc(), F.col("customer_id").desc())
    latest = customer.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1")
    agg = customer.groupBy("customer_pseudo_id").agg(F.min("first_seen_at").alias("_first"),
                                                     F.max("first_seen_at").alias("_change_ts"))
    df = latest.join(agg, "customer_pseudo_id").select("customer_pseudo_id", "postal_code", "region_code",
                                                       F.to_date("_first").alias("first_order_date"), "_change_ts")
    return with_geography_key(df, dim_geography)


def build_dim_product(product):
    return product.select("product_id", "category_en", "category_de", "weight_g", "volume_cm3", "vat_rate",
                          F.lit(None).cast("timestamp").alias("_change_ts"))


# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Gold facts (#40). Full recompute from Silver each run + compare-MERGE on the business key (sync), so only
# changed rows are written: an order reaching a later milestone updates its fact_delivery row.
# - Date keys yyyymmdd, time keys hour*100+minute, -1 when the moment has not happened.
# - SCD2 lookups (customer, product) take the version valid at the order purchase_ts; any failed lookup -> -1.
HANDED_OVER = ["PICKED_UP", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERY_FAILED", "RETURNED"]


def date_key(c):
    return F.when(c.isNull(), F.lit(-1)).otherwise(F.date_format(c, "yyyyMMdd").cast("int"))


def time_key(c):
    return F.when(c.isNull(), F.lit(-1)).otherwise(F.hour(c) * 100 + F.minute(c))


def lookup_key(df, dim, df_col, dim_col, sk, out):
    d = dim.filter(f"`{sk}` <> -1").select(F.col(dim_col).alias(f"_lk_{out}"), F.col(sk).alias(f"_lv_{out}"))
    return (df.join(d, df[df_col] == d[f"_lk_{out}"], "left")
              .withColumn(out, F.coalesce(F.col(f"_lv_{out}"), F.lit(-1).cast("bigint"))).drop(f"_lk_{out}", f"_lv_{out}"))


def scd2_key(df, dim, df_col, dim_col, sk, at_col, out):
    """Surrogate key of the SCD2 version valid at df[at_col] (valid_from <= at < valid_to), else -1."""
    d = dim.filter(f"`{sk}` <> -1").select(F.col(dim_col).alias(f"_sk_bk_{out}"), F.col(sk).alias(f"_sk_v_{out}"),
                                           F.col("valid_from").alias(f"_sk_f_{out}"), F.col("valid_to").alias(f"_sk_t_{out}"))
    cond = ((df[df_col] == d[f"_sk_bk_{out}"]) & (df[at_col] >= d[f"_sk_f_{out}"]) & (df[at_col] < d[f"_sk_t_{out}"]))
    return (df.join(d, cond, "left").withColumn(out, F.coalesce(F.col(f"_sk_v_{out}"), F.lit(-1).cast("bigint")))
              .drop(f"_sk_bk_{out}", f"_sk_v_{out}", f"_sk_f_{out}", f"_sk_t_{out}"))


def order_base(sales_order, customer, dim_customer, dim_warehouse, dim_geography):
    """One row per order: purchase_ts, status, customer_key (SCD2 at purchase), warehouse_key, ship-to geography."""
    cust = customer.select("customer_id", "customer_pseudo_id", F.col("postal_code").alias("_ship_plz"))
    df = sales_order.join(cust, "customer_id", "left")
    df = scd2_key(df, dim_customer, "customer_pseudo_id", "customer_pseudo_id", "customer_key", "purchase_ts", "customer_key")
    df = lookup_key(df, dim_warehouse, "warehouse_code", "warehouse_code", "warehouse_key", "warehouse_key")
    return lookup_key(df, dim_geography, "_ship_plz", "postal_code", "geography_key", "ship_to_geography_key")


def build_fact_order_line(order_line, base, dim_product, dim_seller):
    b = base.select("order_id", "purchase_ts", "order_status", "customer_key", "warehouse_key", "ship_to_geography_key")
    df = order_line.join(b, "order_id", "left")
    df = scd2_key(df, dim_product, "product_id", "product_id", "product_key", "purchase_ts", "product_key")
    df = lookup_key(df, dim_seller, "seller_id", "seller_id", "seller_key", "seller_key")
    return df.select(F.xxhash64("order_id", "item_no").alias("order_line_key"), "order_id", "item_no",
                     date_key(F.col("purchase_ts")).alias("order_date_key"), time_key(F.col("purchase_ts")).alias("order_time_key"),
                     "customer_key", "product_key", "seller_key", "warehouse_key", "ship_to_geography_key", "order_status",
                     F.lit(1).alias("quantity"), "net_amount", "vat_amount", "gross_amount", "freight_amount"), {}


def build_fact_payment(payment, base):
    df = payment.join(base.select("order_id", "purchase_ts", "customer_key"), "order_id", "left")
    return df.select(F.xxhash64("order_id", "payment_seq").alias("payment_key"), "order_id", "payment_seq",
                     date_key(F.col("purchase_ts")).alias("order_date_key"), "customer_key", "payment_type",
                     "installments", "amount"), {}


def build_fact_delivery(base, order_line, wms_movement, shipment_event, dim_carrier):
    """Accumulating snapshot per order; milestones fill in as Silver receives them."""
    ts_of = lambda kind: F.when(F.col("event_type") == kind, F.col("event_ts"))
    wms = wms_movement.filter(F.col("order_id").isNotNull()).groupBy("order_id").agg(
        F.min(ts_of("PICK")).alias("_first_pick"), F.max(ts_of("PICK")).alias("picked_ts"),
        F.max(ts_of("PACK")).alias("packed_ts"), F.max(ts_of("SHIP")).alias("_ship_wms"),
        F.countDistinct(F.when(F.col("event_type") == "SHIP", F.col("item_no"))).alias("_items_shipped"),
        F.max(ts_of("RETURN_RECEIPT")).alias("_returned_ts"))
    st = lambda s: F.when(F.col("status") == s, F.col("event_ts"))
    handed = F.col("status").isin(HANDED_OVER)
    car = shipment_event.groupBy("order_id").agg(
        F.max_by(F.when(handed, F.col("carrier_code")), F.when(handed, F.col("event_ts"))).alias("_carrier_code"),
        F.max(st("DELIVERED")).alias("_delivered_evt"), F.max(st("DELIVERY_FAILED")).alias("_failed_ts"),
        F.max(st("RETURNED")).alias("_returned_carrier"), F.max("event_ts").alias("_last_carrier_ts"))
    items = order_line.groupBy("order_id").agg(F.count("*").alias("_items_ordered"))
    df = base.join(wms, "order_id", "left").join(car, "order_id", "left").join(items, "order_id", "left")
    df = (df.withColumn("shipped_ts", F.coalesce("_ship_wms", "carrier_handover_ts"))
            .withColumn("delivered_ts", F.coalesce(F.col("delivered_ts"), F.col("_delivered_evt")))
            .withColumn("items_ordered", F.coalesce("_items_ordered", F.lit(0)))
            .withColumn("items_shipped", F.coalesce("_items_shipped", F.lit(0))))
    df = df.withColumn("_carrier_code", F.when(F.col("shipped_ts").isNotNull(), F.col("_carrier_code")))
    df = lookup_key(df, dim_carrier, "_carrier_code", "carrier_code", "carrier_key", "carrier_key")
    returned = F.col("_returned_ts").isNotNull() | F.col("_returned_carrier").isNotNull()
    failed = F.col("_failed_ts").isNotNull() & (F.col("delivered_ts").isNull() | (F.col("_failed_ts") > F.col("delivered_ts")))
    status = (F.when(F.col("order_status").isin("canceled", "unavailable"), "canceled").when(returned, "returned")
               .when(failed, "failed").when(F.col("delivered_ts").isNotNull(), "delivered")
               .when(F.col("shipped_ts").isNotNull(), "shipped").when(F.col("packed_ts").isNotNull(), "packed")
               .when(F.col("picked_ts").isNotNull(), "picked").otherwise("open"))
    hours = lambda a, b: (F.unix_timestamp(b) - F.unix_timestamp(a)) / 3600.0
    on_time = F.when(F.col("delivered_ts").isNotNull(),
                     F.col("delivered_ts") < F.date_add(F.col("estimated_delivery_date"), 1).cast("timestamp"))
    # in full: known only once shipped AND the warehouse reported SHIP events (no events = no evidence -> NULL)
    in_full = F.when(F.col("shipped_ts").isNotNull() & (F.col("items_shipped") > 0),
                     F.col("items_shipped") == F.col("items_ordered"))
    df = df.withColumn("is_on_time", on_time).withColumn("is_in_full", in_full)
    return df.select(
        F.xxhash64("order_id").alias("delivery_key"), "order_id", "customer_key", "warehouse_key", "carrier_key",
        "ship_to_geography_key", date_key(F.col("purchase_ts")).alias("purchase_date_key"),
        date_key(F.col("estimated_delivery_date")).alias("promised_date_key"),
        date_key(F.col("delivered_ts")).alias("delivered_date_key"), "purchase_ts", "approved_ts", "picked_ts", "packed_ts",
        "shipped_ts", "delivered_ts",
        F.greatest("purchase_ts", "approved_ts", "picked_ts", "packed_ts", "shipped_ts", "delivered_ts", "_last_carrier_ts",
                   "_returned_ts").alias("last_event_ts"),
        status.alias("delivery_status"), "items_ordered", "items_shipped",
        F.when(F.col("shipped_ts").isNotNull() & F.col("_first_pick").isNotNull(),
               hours(F.col("_first_pick"), F.col("shipped_ts"))).alias("pick_to_ship_hours"),
        F.when(F.col("delivered_ts").isNotNull(), hours(F.col("purchase_ts"), F.col("delivered_ts")) / 24.0).alias("delivery_days"),
        "is_on_time", "is_in_full", (F.col("is_on_time") & F.col("is_in_full")).alias("is_otif")), {}


def build_fact_return(wms_movement, order_line, base, dim_product, dim_warehouse):
    rr = wms_movement.filter(F.col("event_type") == "RETURN_RECEIPT").select(
        "event_id", "order_id", "item_no", "event_ts", F.col("warehouse_code").alias("_return_wh"),
        F.col("quantity_signed").alias("quantity"), "reason_code")
    ol = order_line.select("order_id", "item_no", "product_id", F.col("gross_amount").alias("refund_amount"))
    df = rr.join(ol, ["order_id", "item_no"], "left").join(base.select("order_id", "purchase_ts", "customer_key"), "order_id", "left")
    df = scd2_key(df, dim_product, "product_id", "product_id", "product_key", "purchase_ts", "product_key")
    df = lookup_key(df, dim_warehouse, "_return_wh", "warehouse_code", "warehouse_key", "warehouse_key")
    return df.select(F.xxhash64("event_id").alias("return_key"), "event_id", "order_id", "item_no",
                     date_key(F.col("event_ts")).alias("return_date_key"), "customer_key", "product_key", "warehouse_key",
                     "quantity", "refund_amount", "reason_code"), {}


def build_fact_stock_snapshot(wms_movement, dim_product, dim_warehouse):
    """End-of-day stock per warehouse x product, one row per day with a movement (on_hand carries over between
    rows; a report takes the last row on or before a date). Rows whose product or warehouse is not in Gold yet are
    quarantined (the key is part of the primary key, so -1 would collide)."""
    from pyspark.sql import Window

    qty = lambda cond: F.sum(F.when(cond, F.col("quantity_signed")).otherwise(0))
    day = wms_movement.groupBy("warehouse_code", "product_id", "event_date").agg(
        qty(F.col("event_type") == "GOODS_RECEIPT").alias("receipts_qty"),
        (-qty(F.col("event_type").isin("PICK", "STOCK_ADJUST"))).alias("issues_qty"),
        qty(F.col("event_type") == "RETURN_RECEIPT").alias("returns_qty"),
        F.sum("quantity_signed").alias("_net"))
    w = Window.partitionBy("warehouse_code", "product_id").orderBy("event_date").rowsBetween(Window.unboundedPreceding, 0)
    day = (day.withColumn("on_hand_qty", F.sum("_net").over(w))
              .withColumn("_eod", F.expr("cast(date_add(event_date, 1) as timestamp) - INTERVAL 1 SECOND")))
    day = scd2_key(day, dim_product, "product_id", "product_id", "product_key", "_eod", "product_key")
    day = lookup_key(day, dim_warehouse, "warehouse_code", "warehouse_code", "warehouse_key", "warehouse_key")
    df = day.select(date_key(F.col("event_date")).alias("snapshot_date_key"), "warehouse_key", "product_key",
                    "on_hand_qty", "receipts_qty", "issues_qty", "returns_qty")
    return df, {"fk_product_key": F.col("product_key") != -1, "fk_warehouse_key": F.col("warehouse_key") != -1}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Silver review enrichment (#37) and fact_review (#53).
# - Text = title + message. Only non-empty texts go to the LLM; the cache table silver._llm_cache is keyed by
#   (sha2(text), model), so a text is never sent twice. Reviews whose call failed load with NULL enrichment and
#   are retried on the next run. At most max_new new texts per run (cost and F2 time bound).
# - The LLM answer is validated: unknown topic -> other, sentiment_score clamped to -1..1, a missing or
#   unknown label is derived from the score.
REVIEW_TOPICS = ["delivery", "product_quality", "wrong_item", "packaging", "price", "service", "other"]
SENTIMENTS = ["positive", "neutral", "negative"]
LLM_SYSTEM = (
    "You analyse customer reviews from an online shop. The review text is usually Brazilian Portuguese. "
    "Return only a JSON object with these keys: "
    '"language": ISO 639-1 code of the review text; '
    '"comment_en": a faithful, short English translation without added content; '
    '"sentiment_label": one of positive, neutral, negative; '
    '"sentiment_score": a number from -1 (very negative) to 1 (very positive); '
    '"topic": the main topic, one of delivery, product_quality, wrong_item, packaging, price, service, other.')
LLM_CACHE_SCHEMA = ("llm_text_hash string, llm_model string, language string, comment_en string, sentiment_label string, "
                    "sentiment_score double, topic string, created_at timestamp")


def clean_llm_result(raw):
    """Validated enrichment from an LLM answer (dict). Raises ValueError if it is unusable."""
    if not isinstance(raw, dict):
        raise TypeError("LLM answer is not a JSON object")
    try:
        score = max(-1.0, min(1.0, float(raw.get("sentiment_score"))))
    except (TypeError, ValueError):
        score = None
    label = str(raw.get("sentiment_label") or "").strip().lower()
    if label not in SENTIMENTS:
        if score is None:
            raise ValueError("no usable sentiment")
        label = "positive" if score > 0.25 else "negative" if score < -0.25 else "neutral"
    topic = str(raw.get("topic") or "").strip().lower()
    lang = str(raw.get("language") or "").strip().lower()[:2] or None
    comment = raw.get("comment_en")
    return {"language": lang, "comment_en": str(comment).strip() if comment else None, "sentiment_label": label,
            "sentiment_score": score, "topic": topic if topic in REVIEW_TOPICS else "other"}


def nebius_caller(base_url, api_key, model, timeout=60, retries=3):
    """call(text) -> dict for an OpenAI-compatible chat endpoint; retries 429 / 5xx / network errors with backoff."""
    import json
    import time

    import requests

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def call(text):
        body = {"model": model, "temperature": 0, "max_tokens": 500, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": LLM_SYSTEM}, {"role": "user", "content": text[:4000]}]}
        for attempt in range(retries + 1):
            try:
                r = requests.post(url, headers=headers, json=body, timeout=timeout)
            except requests.RequestException:
                r = None
            if r is not None and r.status_code == 200:
                content = r.json()["choices"][0]["message"]["content"]
                start, end = content.find("{"), content.rfind("}")
                return json.loads(content[start:end + 1])
            if r is not None and r.status_code not in (408, 429) and r.status_code < 500:
                raise RuntimeError(f"LLM call failed: HTTP {r.status_code}: {r.text[:300]}")
            if attempt < retries:
                time.sleep(2 ** (attempt + 1))
        raise RuntimeError("LLM call failed after retries")

    return call


def enrich_reviews(bronze_review, cache_path, call, model, max_new=300, workers=8):
    """(Silver-shaped review DataFrame, stats). `call` may be None (no LLM configured): rows load unenriched."""
    from concurrent.futures import ThreadPoolExecutor

    # concat_ws skips NULLs; strip all surrounding whitespace incl. newlines (F.trim removes spaces only)
    text = F.regexp_replace(F.concat_ws("\n", "title", "message"), r"^\s+|\s+$", "")
    rv = (bronze_review.select("review_id", "order_id", F.col("score").cast("int").alias("score"), "created_ts",
                               text.alias("_text"))
          .withColumn("has_comment", F.length("_text") > 0)
          .withColumn("llm_text_hash", F.when(F.col("has_comment"), F.sha2("_text", 256))))
    exists = DeltaTable.isDeltaTable(spark, cache_path)
    cache = spark.read.format("delta").load(cache_path) if exists else spark.createDataFrame([], LLM_CACHE_SCHEMA)
    cached = cache.filter(F.col("llm_model") == model).select("llm_text_hash")
    todo_df = (rv.filter("has_comment").select("llm_text_hash", "_text").dropDuplicates(["llm_text_hash"])
               .join(cached, "llm_text_hash", "left_anti"))
    pending_total = todo_df.count()
    todo = todo_df.limit(max_new).collect() if call else []
    results, failed, first_error = [], 0, None

    def one(row):
        try:
            return row["llm_text_hash"], clean_llm_result(call(row["_text"]))
        except Exception as e:  # noqa: BLE001 - one bad answer must not stop the batch; retried next run
            return row["llm_text_hash"], e

    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for h, res in pool.map(one, todo):
            if isinstance(res, Exception):
                failed += 1
                first_error = first_error or f"{type(res).__name__}: {res}"[:500]
            else:
                results.append((h, model, res["language"], res["comment_en"], res["sentiment_label"],
                                res["sentiment_score"], res["topic"], now))
    if results:
        spark.createDataFrame(results, LLM_CACHE_SCHEMA).write.format("delta").mode("append").save(cache_path)
        cache = spark.read.format("delta").load(cache_path)
    enr = (cache.filter(F.col("llm_model") == model).dropDuplicates(["llm_text_hash"])
           .select("llm_text_hash", "llm_model", "language", "comment_en", "sentiment_label", "sentiment_score", "topic"))
    df = rv.join(enr, "llm_text_hash", "left").select(
        "review_id", "order_id", "score", "created_ts", "has_comment", "language", "comment_en", "sentiment_label",
        "sentiment_score", "topic", "llm_model", "llm_text_hash")
    stats = {"texts_needing_llm": pending_total, "called": len(todo), "enriched_now": len(results), "failed": failed,
             "still_pending": pending_total - len(results), "first_error": first_error}
    return df, stats


def build_review(enriched, sales_order):
    checks = {}
    return fk(enriched, checks, "order_id", "order_id", sales_order, "order_id"), checks


def build_fact_review(review, base):
    b = base.select("order_id", F.col("customer_key").alias("_ck"), F.col("warehouse_key").alias("_wk"))
    df = review.join(b, "order_id", "left")
    return df.select(F.xxhash64("review_id", "order_id").alias("review_key"), "review_id", "order_id",
                     date_key(F.col("created_ts")).alias("review_date_key"),
                     F.coalesce("_ck", F.lit(-1).cast("bigint")).alias("customer_key"),
                     F.coalesce("_wk", F.lit(-1).cast("bigint")).alias("warehouse_key"),
                     "score", "has_comment", "language", "sentiment_label", "sentiment_score", "topic"), {}


# Write-back tables (#166): current rows of the mirrored bronze.wb_* -> gold.wb_*, WITHOUT changed_by (personal data).
# changed_at = valid_from of the current row. A row whose valid_to is not the open end (9999-12-31) is history, not current.
WB_COLUMNS = {
    "wb_reorder_policy": ["warehouse_code", "material_id", "reorder_point", "safety_stock", "max_stock", "note"],
    "wb_forecast_override": ["category_code", "warehouse_code", "week_start", "override_qty", "reason"],
    "wb_delivery_flag": ["order_id", "flag_type", "comment"],
}


def build_wb(table, bronze):
    current = bronze.filter(F.col("valid_to") >= F.lit("9999-01-01").cast("timestamp"))
    return current.select(*WB_COLUMNS[table], F.col("valid_from").alias("changed_at")), {}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
