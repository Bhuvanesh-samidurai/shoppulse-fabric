# kql/ (owner: DE1)

The Eventhouse schema lives with the item: `fabric/data/kqldb_shoppulse.KQLDatabase/DatabaseSchema.kql`. fabric-cicd applies it on every deploy.

| Table | Columns | Retention | Hot cache |
|---|---|---|---|
| `wms_event` | same as `contracts/bronze/wms_event.yml`, without the `_` metadata columns | 3 days | 1 day |
| `carrier_event` | same as `contracts/bronze/carrier_event.yml`, without the `_` metadata columns | 3 days | 1 day |

- **Streaming ingestion** is on, and the Eventstreams write here with `ProcessedIngestion` in about 30 seconds.
- **Allowed commands:** the schema script may only use the commands Fabric allows there: `.create-merge table`, `.alter table … policy (retention|caching|streamingingestion|…)`, and ingestion mappings. The simplified `softdelete = 3d` syntax is rejected; use the JSON policy form.
- **`fn_orders_anomalies(lookback:timespan = 6h, threshold:real = 2.5)`** (#95): orders per minute per warehouse with anomaly flags.
  Orders reach Gold through SQL DB mirroring, so "orders" here = `dcount(order_id)` of `wms_event` where `event_type == "PICK"`, per 1-minute bin and `warehouse_code`.
  Returns `ts, warehouse_code, orders, baseline, score, flag` (`flag` -1 = drop, 0 = normal, 1 = spike), via `make-series` + `series_decompose_anomalies`.
  The window ends at the latest PICK `event_ts` (not `now()`), so it also works while the replayer runs on virtual time. Raise `threshold` for fewer flags.
  Example: `fn_orders_anomalies(6h, 2.5) | where flag != 0`.
- **Injecting test anomalies** (feature workspaces only): `python -m generator.replay run --agent de1 --start <t> --inject spike|drop --warehouse <code> --at <virtual ts> --factor 5 --inject-minutes 10`.
  Spike adds synthetic PICKs (`order_id` starting `INJ-`, so Silver defers them: no shop order exists); drop keeps about `factor` of the window's PICKs. Each run appends the window to `tests/pipelines/fixtures/anomaly_injections.csv`.
  Check with `ANOMALY_AGENT=de1 python -m pytest tests/pipelines/test_anomaly_fn.py`.
- **Querying:** the engine-level database name is the KQL database **item id**, not its display name.
