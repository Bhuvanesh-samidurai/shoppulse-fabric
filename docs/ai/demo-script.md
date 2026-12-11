# Demo script (3 minutes)

For Bhuvanesh's recording. Written for `shoppulse-feat-ai` (Dev). Switch to `shoppulse-ai-prod` after #104. Resume F2 first, pause it after. Close other Spark sessions.

| Time | Show | Say |
|---|---|---|
| 0:00 | Slide: Power BI report | "Power BI answers the questions we planned for. What about the ones we did not?" |
| 0:20 | Workspace `shoppulse-feat-ai`: `lh_ai`, `da_shoppulse`, notebooks | "A separate workspace. It reads our Gold tables and cannot change them." |
| 0:40 | Open `da_shoppulse`. Ask: "What is our OTIF rate?" | "96.7%, same definition as the report." |
| 1:00 | Ask in German: "Welcher Versanddienstleister hat die schlechteste Pünktlichkeitsquote?" | "It answers in the language of the question. DPD Deutschland, 96.2%." |
| 1:25 | Ask: "What share of reviews is negative?" | "It states its base: 40.5% of scored reviews, 16.1% of all. We taught it that after our first test." |
| 1:50 | Open `ai_review_enriched_explicit` (show review_id, sentiment, topic, ai_model only) | "Reviews are scored and tagged. The model name is on every row. German text stays in this workspace, so do not show the comment column." |
| 2:20 | Open `ai_search_eval`, rank 1 for q05 | "Search by meaning. A fast-delivery question finds fast-delivery reviews. Top 5 is right 8 of 8 times on our test." |
| 2:40 | Slide: limits | "Small Dev sample, 12 questions, cost not measured, and it cannot say 'no answer' in search. A pilot, not a replacement." |
| 3:00 | End | |

Do not show review text or customer ids. Test questions come from `question_set.yml`.
