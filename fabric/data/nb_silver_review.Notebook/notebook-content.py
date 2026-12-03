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

# nb_silver_review (owner: DE1, issue #37)
# bronze.shop_review -> silver.review with LLM enrichment (language, English translation, sentiment, topic).
# - Nebius OpenAI-compatible API: base URL from vl_shoppulse nebius_base_url, key and model from Key Vault
#   (nebius-api-key, nebius-model; #34). The key is never printed or written anywhere.
# - Cache silver._llm_cache by (text hash, model): a text is never sent twice; failed calls retry next run.
# - At most MAX_NEW new texts per run. Without a configured key (feature/Dev before #34) rows load unenriched.
# - comment_en may contain PII: it stays in Silver; Gold keeps score, sentiment and topic only.
# Run after nb_silver_orders (FK order_id -> silver.sales_order).
MAX_NEW = 300
ctx = Ctx("nb_silver_review", "srev")
started = dt.datetime.now(dt.UTC).replace(tzinfo=None)
try:
    call, model = nebius_caller(var("nebius_base_url"), secret("nebius-api-key"), secret("nebius-model")), secret("nebius-model")
except Exception as e:  # noqa: BLE001 - vault or secret not there yet
    if ctx.env not in NONPROD_ENVS:
        raise
    print(f"WARNING: no LLM configured ({type(e).__name__}); reviews load without enrichment (#34)")
    call, model = None, "none"
enriched, stats = enrich_reviews(ctx.bronze_table("shop_review"), ctx.silver_path("_llm_cache"), call, model, MAX_NEW)
log_run(ctx, "silver.review.llm", started, "succeeded", stats["texts_needing_llm"], stats["enriched_now"], stats["failed"],
        error=stats["first_error"])  # first LLM error (never contains the key), for diagnosis
result = load_table(ctx, "review", lambda: build_review(enriched, ctx.table("silver", "sales_order")), ["review_id", "order_id"])
print(result)
print(stats)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
