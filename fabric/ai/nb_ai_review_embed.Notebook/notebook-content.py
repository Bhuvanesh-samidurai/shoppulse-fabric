# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# CELL ********************

# nb_ai_review_embed (owner: AI Engineer, issue #106)
# Review embeddings + brute-force cosine search, all inside lh_ai (PII: review text and vectors never leave the AI workspace).
# - Runs under a USER identity (AI functions, incl. ai.embed, fail as a service principal).
# - Embedding model is PINNED and recorded on every row (lesson from nb_ai_review_enrich_explicit).
# - Two texts per review are embedded and compared: "de" (German translation from ai_review_enriched_explicit) and
#   "orig" (original Portuguese title + message from Dev bronze.shop_review). Queries are embedded with the same model.
# - Incremental on (review_id, order_id, kind). Eval output: lh_ai.ai_search_eval (top 10 per query and kind).
# - Queries live in tests/ai/search_queries.yml (ids only for the labels, tests/ai/search_labels.yml); keep QUERIES in sync.

SRC_WS = "shoppulse-data-dev"
# Feat-only: review text (Bronze/Silver) never reaches Prod AI. parameter.yml swaps this to "prod" in the prod job.
RUN_ENV = "feat"
if RUN_ENV != "feat":
    raise RuntimeError("nb_ai_review_* run in shoppulse-feat-ai on Dev data only; Prod AI reads Gold only")
EMB_MODEL = "text-embedding-ada-002"  # Microsoft default today, pinned so a default change cannot silently alter results
MAX_NEW = 400
TOP_K = 10

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

from pyspark.ml.functions import vector_to_array
from pyspark.sql import functions as F
from synapse.ml.spark import aifunc
from synapse.ml.spark.aifunc.DataFrameExtensions import AIFunctions  # noqa: F401  registers df.ai

aifunc.default_conf.set_embedding_deployment_name(EMB_MODEL)
print("embedding model:", aifunc.default_conf.get_embedding_deployment_name())

ws = notebookutils.runtime.context["currentWorkspaceName"]
ai_path = lambda t: f"abfss://{ws}@onelake.dfs.fabric.microsoft.com/lh_ai.Lakehouse/Tables/dbo/{t}"
bronze = f"abfss://{SRC_WS}@onelake.dfs.fabric.microsoft.com/lh_bronze.Lakehouse/Tables/dbo/shop_review"
EMB, EVAL = ai_path("review_embedding"), ai_path("ai_search_eval")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

de = (spark.read.format("delta").load(ai_path("ai_review_enriched_explicit"))
      .select("review_id", "order_id", F.lit("de").alias("kind"), F.col("comment_de").alias("text")))
orig = (spark.read.format("delta").load(bronze)
        .select("review_id", "order_id", F.lit("orig").alias("kind"),
                F.regexp_replace(F.concat_ws("\n", "title", "message"), r"^\s+|\s+$", "").alias("text")))
docs = de.unionByName(orig).where(F.length("text") > 0).dropDuplicates(["review_id", "order_id", "kind"])

if notebookutils.fs.exists(EMB):
    todo = docs.join(spark.read.format("delta").load(EMB).select("review_id", "order_id", "kind"),
                     ["review_id", "order_id", "kind"], "left_anti")
else:  # first run
    todo = docs
todo = todo.orderBy("review_id", "kind").limit(MAX_NEW).cache()
n = todo.count()
print(f"documents: {docs.count()}, new this run: {n}")

if n:
    e = todo.ai.embed(input_col="text", output_col="vec").where(F.col("vec").isNotNull())
    e = (e.select("review_id", "order_id", "kind", vector_to_array("vec").alias("embedding"))
          .withColumn("dim", F.size("embedding")).withColumn("embedding_model", F.lit(EMB_MODEL))
          .withColumn("embedded_at", F.current_timestamp()))
    e.write.format("delta").mode("append").save(EMB)  # no text column: text stays in its source tables
print("embeddings stored:", spark.read.format("delta").load(EMB).count(),
      "| dims:", [r.dim for r in spark.read.format("delta").load(EMB).select("dim").distinct().collect()])

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Test queries (German and English). Relevant review_ids are labelled BEFORE the run in tests/ai/search_labels.yml.
QUERIES = [
    ("q01", "de", "Paket nie angekommen, Lieferung verspätet"),
    ("q02", "en", "an item from my order was missing"),
    ("q03", "de", "falsche Farbe geliefert"),
    ("q04", "en", "damaged packaging, product leaked"),
    ("q05", "de", "sehr schnelle Lieferung, früher als erwartet"),
    ("q06", "en", "poor quality product"),
    ("q07", "de", "aufdringlicher Geruch"),
    ("q08", "en", "great customer service, would recommend the shop"),
    ("q09", "de", "Rechnung fehlte und Software lässt sich nicht installieren"),   # no match expected
    ("q10", "en", "my dog ate the product"),                                       # no match expected
]
qdf = spark.createDataFrame(QUERIES, ["query_id", "query_lang", "text"])
qv = qdf.ai.embed(input_col="text", output_col="qvec").select("query_id", "query_lang", vector_to_array("qvec").alias("qemb"))
q_model = aifunc.default_conf.get_embedding_deployment_name()
assert q_model == EMB_MODEL, (q_model, EMB_MODEL)  # documents and queries must use the same model

emb = spark.read.format("delta").load(EMB).where(F.col("embedding_model") == EMB_MODEL)
dot = lambda a, b: F.aggregate(F.zip_with(a, b, lambda x, y: x * y), F.lit(0.0), lambda acc, x: acc + x)
norm = lambda a: F.sqrt(dot(a, a))
scored = (qv.crossJoin(emb)
          .withColumn("score", dot(F.col("qemb"), F.col("embedding")) / (norm(F.col("qemb")) * norm(F.col("embedding"))))
          .withColumn("rank", F.row_number().over(
              __import__("pyspark.sql.window", fromlist=["Window"]).Window.partitionBy("query_id", "kind").orderBy(F.desc("score"))))
          .where(F.col("rank") <= TOP_K)
          .select("query_id", "query_lang", "kind", "rank", "review_id", "score",
                  F.lit(EMB_MODEL).alias("embedding_model"), F.current_timestamp().alias("evaluated_at")))
scored.write.format("delta").mode("overwrite").save(EVAL)
display(spark.read.format("delta").load(EVAL).where("rank = 1").orderBy("query_id", "kind"))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
