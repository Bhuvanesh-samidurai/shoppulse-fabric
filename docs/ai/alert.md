# AI alert on orders per minute (#108)

Status: built in `shoppulse-feat-ai`, **rules created stopped**, not yet run end to end.

```mermaid
flowchart LR
  K[kqldb_shoppulse<br/>fn_orders_anomalies #95] -- every 60 s --> A[Activator ac_ai_orders_anomaly]
  A -- rule 1 --> M[Email to the owner]
  A -- rule 2 --> N[nb_ai_explain_anomaly]
  N --> T[(lh_ai.ai_alert)]
```

| Piece | What it does |
|---|---|
| Source | KQL query on `fn_orders_anomalies(6h, 2.5)`. Returns one row per spike episode start per warehouse (the flag turns 1 after not being 1), so a 10-minute spike gives one row, not ten. |
| Rule 1 | Email with warehouse, orders in the minute, expected value and time. Activator allows one action per rule. |
| Rule 2 | Runs `nb_ai_explain_anomaly` with the row as parameters. The notebook builds a 3-sentence explanation (what, where, likely cause as a hypothesis) from Gold context, optionally rewritten by Fabric AI, and logs it in `lh_ai.ai_alert`. |
| Storm guard | Episode logic above, plus the notebook skips a second alert for the same warehouse within 30 minutes (`send = false`). The email rule has no second guard yet. |

## Known limits

- The explanation is **not in the email**. An Activator rule has one action, so the email carries the raw numbers and the explanation lands in `ai_alert`. To put it in the email, wrap the notebook and an Outlook activity in a pipeline that needs a user-owned connection (not built).
- AI rewrite needs the notebook to run under a user. Under a service principal the template ships; `explanation_kind` says which.
- The test data is replayed virtual time (Dec 2025) from the DE1 feature workspace. The source starts with a backfill window of 1-5 Dec 2025 and then follows the watermark.
- Rules run as the Activator owner. Bhuvanesh must take ownership, then switch the rules on.
- Not measured yet: alert latency (target 10 minutes) and the live spike test.
