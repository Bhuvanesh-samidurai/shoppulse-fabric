# ShopPulse in-house AI (Phase 10)

Fabric's own AI on top of the ShopPulse Gold layer, in a separate workspace on a paid F2 capacity. Built 9 Dec 2026 by the AI Engineer agent (`sp-agent-ai`) with Bhuvanesh.

```mermaid
flowchart LR
  subgraph data["shoppulse-data-dev (trial)"]
    B[lh_bronze<br/>shop_review text] --> S[lh_silver<br/>review + Nebius]
    S --> G[lh_gold<br/>star schema]
  end
  subgraph ai["shoppulse-feat-ai (F2)"]
    N[nb_ai_review_enrich<br/>AI functions] --> E[(lh_ai<br/>ai_review_enriched<br/>ai_review_compare)]
    DA[da_shoppulse<br/>Fabric data agent]
  end
  B -. read only .-> N
  S -. read only, comparison .-> N
  G -. read only, SQL endpoint .-> DA
  U((Manager)) -- question DE/EN --> DA
```

## What runs

| Piece | Fabric feature | Identity | Result |
|---|---|---|---|
| Review enrichment | AI functions (`ai.analyze_sentiment`, `ai.classify`, `ai.translate`) on Spark | Bhuvanesh (user). AI functions refuse service principals | 37 Dev reviews enriched, twice. Agreement with Nebius: v1 (default model) sentiment 94.6%, topic 81.1%; v2 (pinned gpt-5-mini) sentiment 91.9%, topic 89.2%. See `notebook-versions.md`: the gap is 1-3 reviews of 37, so read it as roughly 92-95% sentiment and 81-89% topic. |
| Ask ShopPulse | Fabric data agent over Gold, instructions + 7 example queries | Created and configured by `sp-agent-ai` via REST; questions asked as a user | 10 of 12 correct on the first run; after two instruction fixes the three affected questions were re-asked and all pass (see Evaluation). |

## Where the data goes

- Inference runs on Fabric-hosted Azure OpenAI inside the Microsoft service boundary, in Sweden Central (the F2 region). No Nebius or other third-party AI is called from the AI workspace.
- The AI workspace only **reads** ShopPulse Dev (OneLake paths, item share + OneLake role `AgentRead`). It never writes into ShopPulse workspaces.
- Review text may contain personal data. It is read in the enrichment notebook; the German translation stays in `lh_ai` (feature workspace, Dev sample). Gold and the data agent see no free text and no customer identity (pseudonymised).

## Evaluation

Question set: `question_set.yml` (12 questions, 6 German, 6 English). Expected answers are computed by SQL on the same Gold tables (`tests/ai/run_question_set.py`). The agent was asked in the Fabric UI by Bhuvanesh on 9 Dec 2026.

| # | Topic | Result | Note |
|---|---|---|---|
| 1 | GMV gross | Correct | EUR 6,831.96 |
| 2 | GMV net (DE) | Correct | EUR 5,741.15 |
| 3 | OTIF | Correct | 96.7% |
| 4 | Worst carrier (DE) | Correct | DPD Deutschland, 96.2% |
| 5 | Bundesland with most late deliveries | Correct (re-asked) | First asked with threshold 30: no region qualifies, and the agent said so. Re-asked with 10: Nordrhein-Westfalen, 4.8% late (21 orders), as expected. |
| 6 | Pick-to-ship hours by warehouse (DE) | Correct | MUC 46.4, DOR 41.6, HAM 39.6 |
| 7 | Return rate | Correct after fix (re-asked) | First run: refused ("cannot be calculated"). After the instruction fix: 0.0%, no returns recorded yet. |
| 8 | Top categories (DE) | Correct | health_beauty, auto, bed_bath_table |
| 9 | Negative review share | Correct after fix (re-asked) | First run: 16.1% (15 of 93 reviews), different denominator from the Power BI measure. After the fix: 40.5% of scored reviews (15 of 37), and it also states 16.1% of all 93. |
| 10 | Top complaint topic (DE) | Correct | wrong_item, 6 |
| 11 | Black Friday week orders | Correct | 0: the Dev sample ends on 12 Nov 2025 |
| 12 | Delivery days to Bayern (DE) | Correct | 10.2 |

**Score: 10 of 12 on the first run, 12 of 12 after the fixes.** The target was 10. The two misses were a missing instruction (Q7) and an ambiguous question (Q9), not wrong data. Caveat: only Q5, Q7 and Q9 were re-asked after the instruction edits; the other nine answers are from the first run and were not re-tested. Twelve questions on a 5% Dev sample is a smoke test, not a benchmark.

## Limits

- AI functions need a user identity, so enrichment can't run under CI or the agent's service principal yet.
- Data agent answers are checked against SQL on the same Gold tables; questions outside the 12 are not tested.
- Dev data is a 5% sample of the Olist dataset relocated to Germany; warehouse and carrier events are simulated.
- F2 is small: enrichment is capped at 300 reviews per run.

## More

- [architecture.md](architecture.md): diagram, models, access, what stays in the tenant
- [governance.md](governance.md): privacy, identity, traceability, cost
- [evaluation.md](evaluation.md): all results with their runs
- [demo-script.md](demo-script.md): 3-minute recording script
- [notebook-versions.md](notebook-versions.md): v1 vs v2 enrichment
