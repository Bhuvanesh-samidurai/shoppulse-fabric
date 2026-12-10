# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ml_delivery_features (owner: DS, issue #91)
# Gold -> one feature row per order, written to lh_ml.ml_delivery_features (internal table, full overwrite).
# Only facts known at the time of each stage are used. Never read delay_reason, delivered_ts as a feature,
# delivery_days, delivery_status or review data (leakage). delivered_ts and is_on_time only build the label
# and the seller history, and the history only counts orders delivered BEFORE this order was placed.
# Gold source: lh_gold of this workspace; only in shoppulse-feat-* workspaces (no Gold data) it falls back to
# GOLD_WORKSPACE_FALLBACK. Anywhere else a missing fact_delivery raises an error. Run before nb_ml_delivery_train and nb_ml_delivery_score.
import traceback

import requests
from pyspark.sql import Window
from pyspark.sql import functions as F

GOLD_WORKSPACE_FALLBACK = "shoppulse-data-test"
SELLER_PRIOR_RATE, SELLER_PRIOR_WEIGHT = 0.06, 20  # shrink seller late rate towards the typical late share

ws_id = notebookutils.runtime.context["currentWorkspaceId"]


def onelake(ws, lakehouse):
    return f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/{notebookutils.lakehouse.get(lakehouse, ws)['id']}"


ml_root = onelake(ws_id, "lh_ml")


def _log_failure(shell, etype, value, tb, tb_offset=None):
    # Spark driver logs are often unavailable: keep the traceback in lh_ml/Files/ml_logs
    notebookutils.fs.put(f"{ml_root}/Files/ml_logs/nb_ml_delivery_features.txt",
                         "".join(traceback.format_exception(etype, value, tb)), True)
    shell.showtraceback((etype, value, tb), tb_offset=tb_offset)


get_ipython().set_custom_exc((Exception,), _log_failure)


def workspace_id(name):
    token = notebookutils.credentials.getToken("pbi")
    items = requests.get("https://api.fabric.microsoft.com/v1/workspaces",
                         headers={"Authorization": f"Bearer {token}"}, timeout=60).json()["value"]
    return next(w["id"] for w in items if w["displayName"] == name)


gold_ws, gold_root = ws_id, onelake(ws_id, "lh_gold")
if not notebookutils.fs.exists(f"{gold_root}/Tables/dbo/fact_delivery"):  # feature workspaces: empty lh_gold
    ws_name = notebookutils.runtime.context["currentWorkspaceName"]
    if not ws_name.startswith("shoppulse-feat-"):  # never train on another environment's data
        raise RuntimeError(f"lh_gold.dbo.fact_delivery is missing in {ws_name}; the Gold fallback is only "
                           "allowed in shoppulse-feat-* workspaces")
    gold_ws = workspace_id(GOLD_WORKSPACE_FALLBACK)
    gold_root = onelake(gold_ws, "lh_gold")
gold = lambda t: spark.read.format("delta").load(f"{gold_root}/Tables/dbo/{t}")
print("Gold source workspace:", gold_ws)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

fd = gold("fact_delivery")
dim_date = gold("dim_date").select("date_key", F.col("date").alias("d"), "is_holiday_de", "is_q4_peak",
                                   "is_black_friday_week", "is_weekend")
geo = gold("dim_geography").select("geography_key", "lat", "lon", "region_code", "macro_region")
prod = gold("dim_product").select("product_key", "category_en", "weight_g", "volume_cm3")
ol = gold("fact_order_line")
wh_geo = gold("dim_warehouse").join(geo, "geography_key").select(
    "warehouse_key", F.col("lat").alias("wh_lat"), F.col("lon").alias("wh_lon"))
seller_geo = gold("dim_seller").join(geo, "geography_key").select(
    "seller_key", F.col("lat").alias("s_lat"), F.col("lon").alias("s_lon"))

# Order level aggregates from the order lines
lines = ol.join(prod, "product_key", "left")
orders = lines.groupBy("order_id").agg(
    F.sum("quantity").alias("n_units"),
    F.count("*").alias("n_lines"),
    F.countDistinct("seller_key").alias("n_sellers"),
    F.sum(F.col("weight_g") * F.col("quantity")).alias("weight_g"),
    F.sum(F.col("volume_cm3") * F.col("quantity")).alias("volume_cm3"),
    F.sum(F.col("freight_amount").cast("double")).alias("freight"),
    F.sum(F.col("gross_amount").cast("double")).alias("order_value"),
    F.max_by("category_en", F.col("gross_amount")).alias("category_en"),
    F.max_by("seller_key", F.col("gross_amount")).alias("seller_key"),
)


def haversine(lat1, lon1, lat2, lon2):
    p = 3.141592653589793 / 180
    a = (F.sin((lat2 - lat1) * p / 2) ** 2
         + F.cos(lat1 * p) * F.cos(lat2 * p) * F.sin((lon2 - lon1) * p / 2) ** 2)
    return 2 * 6371 * F.asin(F.sqrt(a))


base = (fd.join(orders, "order_id", "left")
        .join(geo.select("geography_key", F.col("lat").alias("c_lat"), F.col("lon").alias("c_lon"),
                         "region_code", "macro_region"),
              fd.ship_to_geography_key == F.col("geography_key"), "left").drop("geography_key")
        .join(wh_geo, "warehouse_key", "left")
        .join(seller_geo, "seller_key", "left")
        .join(dim_date.select(F.col("date_key").alias("purchase_date_key"), "is_holiday_de", "is_q4_peak",
                              "is_black_friday_week"), "purchase_date_key", "left")
        .join(dim_date.select(F.col("date_key").alias("promised_date_key"), F.col("d").alias("promised_date")),
              "promised_date_key", "left"))

# Warehouse backlog proxy: orders placed at the same warehouse in the 48 h before this one
w48 = Window.partitionBy("warehouse_key").orderBy(F.col("purchase_ts").cast("long")).rangeBetween(-172800, -1)

feat = (base
        .withColumn("promised_days", F.datediff("promised_date", F.to_date("purchase_ts")))
        .withColumn("dist_wh_km", haversine(F.col("wh_lat"), F.col("wh_lon"), F.col("c_lat"), F.col("c_lon")))
        .withColumn("dist_seller_km", haversine(F.col("s_lat"), F.col("s_lon"), F.col("c_lat"), F.col("c_lon")))
        .withColumn("weekday", F.dayofweek("purchase_ts"))
        .withColumn("hour", F.hour("purchase_ts"))
        .withColumn("month", F.month("purchase_ts"))
        .withColumn("is_holiday", F.col("is_holiday_de").cast("int"))
        .withColumn("is_peak", (F.coalesce(F.col("is_q4_peak"), F.lit(False))
                                | F.coalesce(F.col("is_black_friday_week"), F.lit(False))).cast("int"))
        .withColumn("wh_orders_48h", F.count("*").over(w48))
        # handover features: null until the parcel is handed over
        .withColumn("handling_hours", (F.col("shipped_ts").cast("long") - F.col("purchase_ts").cast("long")) / 3600)
        .withColumn("carrier_known", F.col("shipped_ts").isNotNull())
        .withColumn("late", F.when(F.col("is_on_time").isNull(), None)
                    .otherwise((~F.col("is_on_time")).cast("int"))))

# Seller history known at purchase: share of the seller's earlier-delivered orders that were late
hist = feat.select("seller_key", F.col("delivered_ts").alias("h_deliv"), F.col("late").alias("h_late")) \
    .where(F.col("h_deliv").isNotNull())
cur = feat.select("delivery_key", "seller_key", "purchase_ts")
seller_hist = (cur.join(hist, (cur.seller_key == hist.seller_key) & (hist.h_deliv < cur.purchase_ts), "left")
               .groupBy("delivery_key")
               .agg(F.count("h_late").alias("seller_prior_n"), F.sum("h_late").alias("seller_prior_late")))
feat = (feat.join(seller_hist, "delivery_key", "left")
        .withColumn("seller_prior_n", F.coalesce("seller_prior_n", F.lit(0)))
        .withColumn("seller_late_rate",
                    (F.coalesce(F.col("seller_prior_late"), F.lit(0)) + SELLER_PRIOR_RATE * SELLER_PRIOR_WEIGHT)
                    / (F.col("seller_prior_n") + SELLER_PRIOR_WEIGHT)))

cols = ["delivery_key", "order_id", "warehouse_key", "carrier_key", "ship_to_geography_key", "promised_date_key",
        "purchase_ts", "shipped_ts", "delivered_ts", "delivery_status", "late",
        "promised_days", "n_units", "n_lines", "n_sellers", "weight_g", "volume_cm3", "freight", "order_value",
        "category_en", "region_code", "macro_region", "dist_wh_km", "dist_seller_km", "weekday", "hour", "month",
        "is_holiday", "is_peak", "wh_orders_48h", "seller_prior_n", "seller_late_rate",
        "handling_hours", "pick_to_ship_hours", "carrier_known"]
out = feat.select(*cols).withColumn("_features_at", F.current_timestamp())
out.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(f"{ml_root}/Tables/dbo/ml_delivery_features")
n = spark.read.format("delta").load(f"{ml_root}/Tables/dbo/ml_delivery_features")
print("feature rows:", n.count(), "labelled:", n.where(F.col("late").isNotNull()).count())

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
