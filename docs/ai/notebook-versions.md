# Two versions of the review-enrichment notebook

Both live in `shoppulse-feat-ai` and in `fabric/ai/`. Keep both: the pair explains a design choice.

| | `nb_ai_review_enrich` (v1) | `nb_ai_review_enrich_explicit` (v2, **active**) |
|---|---|---|
| Model | Microsoft's default deployment, whatever it is today (docs: gpt-5-mini) | Pinned in code: `MODEL = "gpt-5-mini"` via `aifunc.default_conf.set_deployment_name` |
| Model recorded | `ai_model = "fabric-ai-functions"` (a label, not the model) | `ai_model` = the deployment name actually configured, on every row and in the comparison table |
| Output tables | `ai_review_enriched`, `ai_review_compare` | `ai_review_enriched_explicit`, `ai_review_compare_explicit` |
| Model confirmation | not available | `df.ai.stats` shows `model = gpt-5-mini`, `client_type = fabric_llm_endpoint`. Its token counters stayed at 0 in our run, so token usage and F2 cost are **not measured** (Capacity Metrics app would be the source). |

## The interview story

1. **First version, fast:** call the AI functions with defaults and measure quality against Nebius (sentiment agreement 94.6%, topic 81.1% on 37 reviews).
2. **Problem found by a reviewer:** the default model is chosen by Microsoft and can change (Microsoft already announced retiring gpt-4.1 in favour of gpt-5 models). Without recording the model, the same notebook could give different numbers next quarter and nobody could tell why.
3. **Second version:** pin the model in code and store it in every row, so every number is traceable to a model. Cost: one line of config and one column.
4. **Trade-off kept honest:** the data agent's model is Microsoft-managed and cannot be pinned or recorded. Only the notebook path is fully traceable.

Which model produced which rows is a data-lineage question, not only an AI one.

## First results (9-10 Dec 2026, 37 Dev reviews, compared with Nebius)

| | v1 default model | v2 pinned `gpt-5-mini` |
|---|---|---|
| Sentiment agreement | 94.6% (35 of 37) | 91.9% (34 of 37) |
| Topic agreement | 81.1% (30 of 37) | 89.2% (33 of 37) |
| Rated "mixed" | 1 | 2 |

**What this shows, and what it does not:**
- The two versions disagree on 1-3 of 37 reviews. With 37 reviews that is noise, not a quality difference. Do not claim one is better.
- The same model name gave different labels. Two causes are possible and I cannot separate them from this data: GPT-5-series models accept only the default temperature, so repeated runs are not deterministic; or v1's "default" was not the model the docs name. Pinning the model records *which* model ran; it does not make the answers repeatable.
- On the 15 reviews Nebius calls negative, v1 agrees on 15 and v2 on 14 (one rated mixed). The disagreements are at the edges: neutral vs positive and mixed.
- A fair test needs more reviews (the full Prod replay has thousands) and a second human-labelled column.
