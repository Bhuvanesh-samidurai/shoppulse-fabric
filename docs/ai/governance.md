# ShopPulse in-house AI: governance

| Topic | Rule | How it is kept |
|---|---|---|
| Data location | Data stays in the Microsoft service boundary, Fabric F2, Sweden Central. No outside AI provider. | No external endpoints or keys in the AI workspace. |
| Personal data | Review text can hold personal details. Customers are pseudonymised before Gold. | Text, translations and vectors stay in `lh_ai`. The embedding table has no text column (tested in `tests/ai/test_search_labels.py`). Docs and PRs cite review ids and topics only. |
| Write access | AI reads, never writes into ShopPulse. | Read-only item share + `AgentRead` role. Agent owns only `fabric/ai/*`, `docs/ai/*`, `tests/ai/*` (CI path guard). |
| Identity | One robot login per agent. | `sp-agent-ai` has Admin on the AI workspace only. Secrets stay in git-ignored env files. |
| Model traceability | Every AI-written row says which model made it. | `ai_model` and `embedding_model` columns. The data agent model is Microsoft-managed and cannot be recorded. |
| Reproducibility | Not guaranteed. GPT-5 models run at default temperature. | Pinning records the model, it does not make labels repeatable. Treat 1-3 of 37 label differences as noise. |
| Answer guardrails | The data agent answers only from Gold tables, using written KPI definitions, and states its denominator. | `data_agent_instructions.md` and 7 example queries; 12-question check against SQL. |
| Cost | F2 is small. | Enrichment capped at 300 new reviews per run. Token use and capacity cost are **not measured** (the stats counters read 0). Pause F2 when idle. |
| Model terms | Models are Microsoft-hosted under Fabric's terms. | No model weights are downloaded or redistributed. Terms are Microsoft's, not ours. |
| Release | Nothing reaches Prod without review. | Product owner merges. No deploy to Test/Prod from this agent. |
