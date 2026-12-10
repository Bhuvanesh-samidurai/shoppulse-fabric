# ShopPulse in-house AI: evaluation

Every number below comes from one run. All runs are on the Dev sample (167 orders, 93 reviews, 37 with text), 9-10 Dec 2026. It proves the method, not production scale.

## 1. Review enrichment (#105)

37 reviews, agreement with the earlier Nebius labels. Source: `notebook-versions.md`.

| | v1 default model | v2 pinned `gpt-5-mini` |
|---|---|---|
| Sentiment | 94.6% (35/37) | 91.9% (34/37) |
| Topic | 81.1% (30/37) | 89.2% (33/37) |
| "mixed" | 1 | 2 |

The versions differ by 1-3 reviews. That is noise. No version is claimed better.

## 2. Ask ShopPulse (#107)

12 questions (6 DE, 6 EN), expected answers from SQL on the same Gold tables. **10/12 first run, 12/12 after two instruction fixes** (return rate with no returns = 0%; review share states its denominator). Only Q5, Q7, Q9 were re-asked after the fixes. Detail table: `README.md`. A smoke test, not a benchmark.

## 3. Search by meaning (#106)

37 reviews embedded twice (German translation, original Portuguese) with `text-embedding-ada-002`. 10 queries (5 DE, 5 EN); right answers labelled before the run (`tests/ai/search_labels.yml`). Run on 10 Dec 2026, scored as `sp-agent-ai`. Source: comment on issue #106.

| Text embedded | hit@1 | hit@5 | MRR | random hit@5 |
|---|---|---|---|---|
| German translation | 75% | 100% | 0.84 | 34% |
| Original Portuguese | 88% | 100% | 0.91 | 34% |

- 8 answerable queries: a right review is in the top 5 every time, first for 6 of 8.
- Slowest: q02 (missing item) first hit at rank 4 in both versions.
- German vs Portuguese differs by one query of 8: noise.
- The 2 no-match queries still scored 0.76-0.84, as high as real answers (0.82-0.93). A score cutoff cannot detect "no answer".
- Labels were written by the AI Engineer, not independently.

## 4. Not measured / not done

- Token use and F2 cost (counters read 0). Source would be the Capacity Metrics app.
- AI alert (#108), Prod deployment (#104), full-scale run.
- Repeatability of labels across runs.
