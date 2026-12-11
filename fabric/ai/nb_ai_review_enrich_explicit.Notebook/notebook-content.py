# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ai_review_enrich_explicit (owner: AI Engineer, issue #105) - v2, ACTIVE version
# Same logic as nb_ai_review_enrich (v1, default model, kept as the simple baseline), but the model is pinned
# and written into every row, so the model behind the numbers is a fact in the data, not an assumption.
# v1 uses Microsoft's default deployment; v2 sets aifunc.default_conf.set_deployment_name(MODEL) and records it.
# Review text -> lh_ai.ai_review_enriched with Fabric AI functions (Fabric-hosted Azure OpenAI, Microsoft boundary).
# - Runs under a USER identity: AI functions fail as a service principal ("workload operation context missing", 9 Dec spike).
# - Reads ShopPulse Dev by OneLake path (read only): bronze.shop_review (text) and silver.review (Nebius output, for comparison).
# - Incremental by (review_id, order_id): a review is enriched once. At most MAX_NEW reviews per run (F2 is small).
# - comment_de may contain PII: it stays in lh_ai, never leaves the AI workspace.

SRC_WS = "shoppulse-data-dev"
# Feat-only: review text (Bronze/Silver) never reaches Prod AI. parameter.yml swaps this to "prod" in the prod job.
RUN_ENV = "feat"
if RUN_ENV != "feat":
    raise RuntimeError("nb_ai_review_* run in shoppulse-feat-ai on Dev data only; Prod AI reads Gold only")
MAX_NEW = 300
MODEL = "gpt-5-mini"  # Fabric-hosted Azure OpenAI deployment; Microsoft default today, pinned so a default change cannot silently alter results
TOPICS = ["delivery", "product_quality", "wrong_item", "packaging", "price", "service", "other"]

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

from pyspark.sql import functions as F
from synapse.ml.spark import aifunc
from synapse.ml.spark.aifunc.DataFrameExtensions import AIFunctions  # noqa: F401  registers df.ai

aifunc.default_conf.set_deployment_name(MODEL)
print("AI functions model:", aifunc.default_conf.get_deployment_name())

src = lambda lh, t: f"abfss://{SRC_WS}@onelake.dfs.fabric.microsoft.com/{lh}.Lakehouse/Tables/dbo/{t}"
ws = notebookutils.runtime.context["currentWorkspaceName"]
OUT = f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/lh_ai.Lakehouse/Tables/dbo/ai_review_enriched_explicit"
CMP = f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/lh_ai.Lakehouse/Tables/dbo/ai_review_compare_explicit"

text = F.regexp_replace(F.concat_ws("\n", "title", "message"), r"^\s+|\s+$", "")
reviews = (spark.read.format("delta").load(src("lh_bronze", "shop_review"))
           .select("review_id", "order_id", text.alias("text"))
           .where(F.length("text") > 0)
           .withColumn("text_hash", F.sha2("text", 256))
           .dropDuplicates(["review_id", "order_id"]))

if notebookutils.fs.exists(OUT):
    todo = reviews.join(spark.read.format("delta").load(OUT).select("review_id", "order_id"), ["review_id", "order_id"], "left_anti")
else:  # first run
    todo = reviews
todo = todo.orderBy("text_hash").limit(MAX_NEW).cache()
n = todo.count()
print(f"reviews with text: {reviews.count()}, new this run: {n}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

if n:
    out = todo.ai.analyze_sentiment(input_col="text", output_col="sentiment")
    out = out.ai.classify(labels=TOPICS, input_col="text", output_col="topic")
    out = out.ai.translate(to_lang="german", input_col="text", output_col="comment_de")
    ai_out = out  # keep the DataFrame that carries .ai.stats (select/where below creates a new one)
    out = (out.select("review_id", "order_id", "text_hash", "sentiment", "topic", "comment_de",
                      F.lit(aifunc.default_conf.get_deployment_name()).alias("ai_model"), F.current_timestamp().alias("enriched_at"))
              .where(F.col("sentiment").isNotNull()))  # failed rows retry next run
    out.write.format("delta").mode("append").save(OUT)
    print(f"written: {spark.read.format('delta').load(OUT).count()} rows in ai_review_enriched_explicit")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Agreement with the Nebius enrichment in silver.review (same review, same label sets).
ai = spark.read.format("delta").load(OUT)
neb = spark.read.format("delta").load(src("lh_silver", "review")).select(
    "review_id", "order_id", F.col("sentiment_label").alias("neb_sentiment"), F.col("topic").alias("neb_topic"))
j = ai.join(neb, ["review_id", "order_id"]).where(F.col("neb_sentiment").isNotNull())
cmp = j.agg(
    F.count("*").alias("compared"),
    F.avg((F.col("sentiment") == F.col("neb_sentiment")).cast("int")).alias("sentiment_agreement"),
    F.avg((F.col("topic") == F.col("neb_topic")).cast("int")).alias("topic_agreement"),
    F.avg((F.col("sentiment") == "mixed").cast("int")).alias("ai_mixed_share"),
    F.first(F.lit(MODEL)).alias("ai_model"),
).withColumn("measured_at", F.current_timestamp())
cmp.write.format("delta").mode("append").save(CMP)
display(cmp)
display(j.groupBy("neb_sentiment").pivot("sentiment").count().orderBy("neb_sentiment"))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# df.ai.stats: its `model` and `client_type` fields confirm which deployment answered (gpt-5-mini via fabric_llm_endpoint).
# Its token counters read 0 even after 10 enriched reviews (10 Dec run), so they are NOT used for cost; use the Capacity Metrics app.
if n:
    ai_out.ai.stats.show(truncate=False)  # a DataFrame: tokens and the model that actually ran

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
