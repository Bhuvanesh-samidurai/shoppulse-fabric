# ShopPulse handbook

| File | Content | State |
|---|---|---|
| [01-architecture.md](01-architecture.md) | Every part, how they connect, one order end to end, interview questions | Written |
| [02-rebuild-guide.md](02-rebuild-guide.md) | Steps for a new trial | Written, never tried |
| [A-data-path.md](03-code-walkthrough/A-data-path.md) | SQL, contracts, events, Bronze, Silver, Gold, write-back | Written |
| [B-ml-ai.md](03-code-walkthrough/B-ml-ai.md) | Machine learning and in-house AI | Written |
| [C-bi-app.md](03-code-walkthrough/C-bi-app.md) | Semantic model, all 88 measures, reports, dashboard, app | Written |
| [D-platform.md](03-code-walkthrough/D-platform.md) | Generator, CI/CD, bootstrap, tests | Written |

| [04-items-and-flows.md](04-items-and-flows.md) | Every item per workspace, connections, trigger, real time or scheduled, flow diagram | Written from the repo |

| [05-ask-shoppulse-options.md](05-ask-shoppulse-options.md) | Data agent vs Ask ShopPulse vs Microsoft Copilot, and how to connect the app | Checked on Microsoft Learn; connection untested |

| [06-business-scenarios-and-security.md](06-business-scenarios-and-security.md) | App data source, one app or many, security, five scenarios, interview lines | Designs, not built |

| [07-scenarios-table.html](07-scenarios-table.html) | Ten scenarios in one detailed table (open in a browser) | Designs, not built |

| [09-acting-as-the-agents.md](09-acting-as-the-agents.md) | How to ask Claude to act as each agent after the Azure subscription ends, and the backup list | Written |

Start with 01, then 04, then read A to D in order. In A to D, **(stated)** means the reason is written in the code or docs; **(inferred)** means it is a reading of the code. Written from `dev` commit `6d52c45` by four helper agents; only a sample of their claims was checked. Generated files (report JSON, DDL notebooks) are explained by pattern, not line by line.

## Bugs found while writing (nothing fixed)

Confirmed by reading the code, not by running it:

| Problem | Effect |
|---|---|
| `nb_silver_lib.sync` deletes target rows missing from the input, with no empty-input guard | A row that turns bad is removed from Silver; an empty source would empty the table |
| Quarantine is appended on every run | The same bad row piles up |
| `nb_silver_selftest` says it never writes `ops.run_log`, but writes its failures there | Misleading comment |
| Delivery scorer joins an empty list when there are no open orders | The notebook would fail |
| `rpt_shoppulse` has 6 pages, `gen_report.py` writes 5 | Regenerating loses a page |
| Customer voice has carrier and category slicers, but reviews have no carrier or product relationship | Those slicers do not filter the review visuals |

Reported by the helpers, not checked: see the "Watch out" notes in A to C. In particular: regional managers compare regional actuals with a national forecast; the reorder service level is chosen on the same days it is reported on; only 28 of 88 measures are tested.

Other sources: `SPEC.md`, `docs/cicd.md`, `docs/data-model.md`, `docs/model-cards`, `docs/ai`.

These files are not committed to git yet.
