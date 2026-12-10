# ShopPulse in-house AI: architecture

One rule: the AI workspace reads the finished business tables and writes only into its own lakehouse.

```mermaid
flowchart LR
  subgraph data["ShopPulse data workspace (Dev, earlier phases)"]
    SRC[Shop DB + warehouse/carrier events] --> B[lh_bronze raw]
    B --> S[lh_silver clean, pseudonymised]
    S --> G[lh_gold star schema]
    G --> PBI[Power BI report: fixed KPIs]
  end
  subgraph ai["shoppulse-feat-ai (F2, Sweden Central)"]
    E[nb_ai_review_enrich_explicit<br/>AI functions, model pinned] --> L[(lh_ai<br/>enriched, compare)]
    V[nb_ai_review_embed<br/>ai.embed, model pinned] --> L
    DA[da_shoppulse<br/>Fabric data agent]
  end
  B -. read only .-> E
  S -. read only .-> E
  L --> V
  G -. read only, role AgentRead .-> DA
  M((Manager)) -- question DE or EN --> DA
```

## Components

| Piece | Fabric feature | Reads | Writes | Runs as |
|---|---|---|---|---|
| Review enrichment (`nb_ai_review_enrich_explicit`; v1 kept, see `notebook-versions.md`) | AI functions: sentiment, topic, German translation | Dev Bronze `shop_review`, Silver `review` | `lh_ai.ai_review_enriched_explicit`, `ai_review_compare_explicit` | A user. AI functions refuse service principals. |
| Review search (`nb_ai_review_embed`) | `ai.embed`, brute-force cosine in Spark | `lh_ai` enriched table, Bronze `shop_review` | `lh_ai.review_embedding` (vectors, no text), `ai_search_eval` | A user |
| Ask ShopPulse (`da_shoppulse`) | Fabric data agent | Dev Gold tables (selected `fact_`/`dim_`) | nothing | Created by `sp-agent-ai` via REST; questions asked as a user |

## Models

| Use | Model | How pinned | Traceable? |
|---|---|---|---|
| Sentiment, topic, translation | `gpt-5-mini` | `aifunc.default_conf.set_deployment_name`, stored in `ai_model` per row | Yes |
| Embeddings | `text-embedding-ada-002` | `set_embedding_deployment_name`, stored in `embedding_model` per row | Yes |
| Data agent | Chosen and managed by Microsoft | Cannot be pinned | No. Documented limit. |

## What stays in the tenant

- Inference runs on Fabric-hosted Azure OpenAI inside the Microsoft service boundary, in the F2 region (Sweden Central). Not on our own hardware. No third-party AI service is called, and the AI workspace holds no API keys or Key Vault access.
- The older Silver step that uses Nebius (external) is unchanged and is not part of this layer.
- Review text, German translations and vectors stay in `lh_ai`. They never appear in the repo, PRs or docs.

## Access

| Identity | Rights |
|---|---|
| `sp-agent-ai` | Admin on the AI workspace only; read on Dev Gold via item share + OneLake role `AgentRead` (`infra/bootstrap/grant_read.py`) |
| `sp-agent-mgr` | Viewer on the AI workspace |
| Other agents | None. CI path guard (`infra/ci/ownership.yml`) limits `ai/*` branches to `fabric/ai/*`, `docs/ai/*`, `tests/ai/*`. |

## Not built

- AI alert on anomalies (#108, waiting on #95).
- Deployment to `shoppulse-ai-prod` (#104): needs Prod Gold data, fabric-cicd support for the data agent, and parameters for the IDs hard-coded in the Dev export.
- Eventhouse vector store (optional stretch). The data agent cannot use embeddings, so it cannot do search by meaning.
