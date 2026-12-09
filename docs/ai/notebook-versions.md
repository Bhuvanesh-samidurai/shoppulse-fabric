# Two versions of the review-enrichment notebook

Both live in `shoppulse-feat-ai` and in `fabric/ai/`. Keep both: the pair explains a design choice.

| | `nb_ai_review_enrich` (v1) | `nb_ai_review_enrich_explicit` (v2, **active**) |
|---|---|---|
| Model | Microsoft's default deployment, whatever it is today (docs: gpt-5-mini) | Pinned in code: `MODEL = "gpt-5-mini"` via `aifunc.default_conf.set_deployment_name` |
| Model recorded | `ai_model = "fabric-ai-functions"` (a label, not the model) | `ai_model` = the deployment name actually configured, on every row and in the comparison table |
| Output tables | `ai_review_enriched`, `ai_review_compare` | `ai_review_enriched_explicit`, `ai_review_compare_explicit` |
| Token usage | not printed | `df.ai.stats` (input, output, cached, reasoning tokens) printed for the cost note |

## The interview story

1. **First version, fast:** call the AI functions with defaults and measure quality against Nebius (sentiment agreement 94.6%, topic 81.1% on 37 reviews).
2. **Problem found by a reviewer:** the default model is chosen by Microsoft and can change (Microsoft already announced retiring gpt-4.1 in favour of gpt-5 models). Without recording the model, the same notebook could give different numbers next quarter and nobody could tell why.
3. **Second version:** pin the model in code and store it in every row, so every number is traceable to a model. Cost: one line of config and one column.
4. **Trade-off kept honest:** the data agent's model is Microsoft-managed and cannot be pinned or recorded. Only the notebook path is fully traceable.

Which model produced which rows is a data-lineage question, not only an AI one.
