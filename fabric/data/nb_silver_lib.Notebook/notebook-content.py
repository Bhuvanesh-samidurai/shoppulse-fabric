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
        self.bronze, self.silver = root("lh_bronze"), root("lh_silver")
        self.run_log = self.silver + "/Tables/ops/run_log"

    def bronze_table(self, name):
        return spark.read.format("delta").load(f"{self.bronze}/Tables/dbo/{name}")

    def silver_path(self, name):
        return f"{self.silver}/Tables/dbo/{name}"


def pseudo_salt(ctx):
    """Salt for customer_pseudo_id. Key Vault secret `pseudo-salt` once vl_shoppulse has key_vault_uri (#34).
    Until then feature/Dev use a fixed placeholder (5% synthetic sample only); Test/Prod fail."""
    try:
        kv = notebookutils.variableLibrary.get("$(/**/vl_shoppulse/key_vault_uri)")
    except Exception:  # noqa: BLE001 - the variable does not exist until #34 adds it
        kv = None
    if kv:
        return notebookutils.credentials.getSecret(kv, SALT_SECRET)
    if ctx.env in NONPROD_ENVS:
        print(f"WARNING: no key_vault_uri in vl_shoppulse; using the non-prod placeholder salt in env '{ctx.env}' (#34)")
        return "shoppulse-nonprod-placeholder-salt"
    raise RuntimeError(f"No pseudonymisation salt for env '{ctx.env}': set key_vault_uri in vl_shoppulse (#34)")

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


def conform(df, schema, constraints, checks=None):
    """Cast df to schema and split it. Returns (good, bad); bad has an extra `_reason` column.
    `constraints` are SQL strings on the cast columns; `checks` are boolean Columns on df (e.g. FK flags)."""
    checks = checks or {}
    cast = [F.col(f.name).cast(f.dataType).alias(f.name) for f in schema]
    flags = [F.coalesce(c, F.lit(False)).alias(f"_chk_{n}") for n, c in checks.items()]
    df = df.select(*cast, *flags)
    reasons = [F.when(F.col(f.name).isNull(), F.lit(f"{f.name} is NULL")) for f in schema if not f.nullable]
    reasons += [F.when(~F.coalesce(F.expr(e), F.lit(False)), F.lit(f"check {n} failed")) for n, e in constraints.items()]
    reasons += [F.when(~F.col(f"_chk_{n}"), F.lit(f"check {n} failed")) for n in checks]
    df = df.withColumn("_reason", F.concat_ws("; ", *reasons)).drop(*[f"_chk_{n}" for n in checks])
    return df.filter(F.col("_reason") == "").drop("_reason"), df.filter(F.col("_reason") != "")


def sync(good, path, key):
    """MERGE good into path: insert new, update changed, delete missing. Returns (inserted, updated, deleted)."""
    good = good.dropDuplicates(key)
    compare = [c for c in good.columns if c not in key and c not in TECH_COLS]
    changed = " OR ".join(f"NOT (t.`{c}` <=> s.`{c}`)" for c in compare) or "false"
    on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in key)
    target = DeltaTable.forPath(spark, path)
    before = target.history(1).select("version").first()[0]
    (target.alias("t").merge(good.alias("s"), on)
        .whenMatchedUpdateAll(condition=changed)
        .whenNotMatchedInsertAll()
        .whenNotMatchedBySourceDelete()
        .execute())
    last = target.history(1).select("version", "operation", "operationMetrics").first()
    if last["version"] == before:  # a MERGE that changes nothing makes no commit on this runtime
        return 0, 0, 0
    m = last["operationMetrics"] or {}
    return tuple(int(m.get(k, 0)) for k in ("numTargetRowsInserted", "numTargetRowsUpdated", "numTargetRowsDeleted"))


def apply(src, checks, target_path, quarantine_path, key, run_id):
    """conform + quarantine + sync for one table. Returns a metrics dict."""
    schema = spark.read.format("delta").load(target_path).schema
    src = src.withColumn("_updated_at", F.current_timestamp()).withColumn("_run_id", F.lit(run_id))
    good, bad = conform(src, schema, table_constraints(target_path), checks)
    good = good.cache()
    n_in, n_bad = src.count(), bad.count()
    if n_bad:
        bad.write.format("delta").mode("append").option("mergeSchema", "true").save(quarantine_path)
    ins, upd, dele = sync(good, target_path, key)
    good.unpersist()
    return {"rows_in": n_in, "quarantined": n_bad, "inserted": ins, "updated": upd, "deleted": dele}


def log_run(ctx, table, started, status, rows_in=None, rows_out=None, rows_q=None, error=None):
    row = [(ctx.run_id, table, ctx.notebook, ctx.env, started, dt.datetime.now(dt.UTC).replace(tzinfo=None),
            status, rows_in, rows_out, rows_q, None, error)]
    spark.createDataFrame(row, spark.read.format("delta").load(ctx.run_log).schema) \
        .write.format("delta").mode("append").save(ctx.run_log)


def load_table(ctx, table, build, key):
    """Load silver.<table>: build() returns (source DataFrame, extra checks)."""
    started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    try:
        src, checks = build()
        m = apply(src, checks, ctx.silver_path(table), ctx.silver_path(f"_quarantine_{table}"), key, ctx.run_id)
        log_run(ctx, f"silver.{table}", started, "succeeded", m["rows_in"], m["inserted"] + m["updated"], m["quarantined"])
        return {"table": f"silver.{table}", **m}
    except Exception as e:
        log_run(ctx, f"silver.{table}", started, "failed", error=str(e)[:2000])
        raise

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Transforms: Bronze DataFrames in, (Silver-shaped DataFrame, extra checks) out.

def _known_postal(df, geography):
    keys = geography.select(F.col("postal_code").alias("_geo_plz")).distinct()
    df = df.join(keys, df["postal_code"] == keys["_geo_plz"], "left")
    return df, {"fk_postal_code": F.col("_geo_plz").isNotNull()}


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

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
