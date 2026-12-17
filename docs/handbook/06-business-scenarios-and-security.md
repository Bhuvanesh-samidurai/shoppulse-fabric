# Business scenarios, apps in an organisation, and security

Written 2026-12-14. Product facts from Microsoft Learn; ShopPulse facts from the code. The combined setups below are **designs, not built**.

## 1. Where the current app gets its data

```
Dev Gold (lh_gold) --SQL queries--> export_fixtures.py --> fixtures.json --> packed into the app
   (run by hand)
```

- The app's only data source is that file: totals and pseudonymous order ids, no customer columns.
- It does not query the lakehouse or the semantic model while running.
- New data appears only after: export again, then deploy again.
- Writing back is a separate path (`udf_writeback`), proven from the Fabric portal, not from the app.

Live data would mean a Fabric Apps connector to the semantic model: DAX runs as the signed-in user.

## 2. Changing the app compared with Power BI

| | Power BI report | Our Fabric App |
|---|---|---|
| Change a visual | Drag and drop | Edit React/TypeScript code |
| Test | Look at it | `npm test`, `npm run dev` |
| Publish | Publish button or pipeline | `npx rayfin up` with a user sign-in; outside our CI |
| Who can do it | Report developer | Developer, or an AI agent with a developer reviewing |
| Good for | Analysis | A guided process with actions |

Size today: 31 source files, about 2,900 lines.

## 3. One app or many?

Recommendation: **one app per business process and audience** (for example "Order desk", "Inventory planning"), not one per report and not one app for everything. Put security in the data (semantic model roles), so every app inherits it.

- Power BI **org apps** (generally available) allow several per workspace, up to 25 audiences each. Fabric Apps can be included, but access to their models and lakehouses is not passed on automatically.
- Fabric Apps are listed as **preview** on the org apps page, and consumers must be in the same tenant.

## 4. Security

### Today
| Area | State |
|---|---|
| Model row security | 17 roles by German state (filters customers and carrier recommendations) |
| Object-level security | **None in the model**, although `SPEC.md` says personal columns are hidden this way. Gold holds no names or addresses |
| App sign-in | Hosting is "protected": sign-in needed to load it |
| App row security | **None.** Everyone who can open it sees the same numbers |
| Write-back | Procedure with EXECUTE only; `changed_by` recorded. Restricted-user test not done |

### With a live connection
| Layer | Control |
|---|---|
| Open the app | Share it ("Run and interact") |
| Read data | Read and Build on the semantic model |
| Rows | Model roles. In Power BI they do not restrict workspace Admins, Members or Contributors, so test with a Viewer |
| Columns | Object-level security; a hidden column returns a "cannot be found" error. Also only for Viewers |
| Actions | Execute on the function, `wb_writer` in SQL |
| Agent | Runs as the asking user; needs access to the agent and its sources |

Note: Build permission also lets a user query the model outside the app, within the same row and column rules. Microsoft's Fabric Apps pages do not state outright that row security applies to app queries, so test it.

## 5. Five scenarios

| # | Scenario | Combination | Setup (2 lines) | Security |
|---|---|---|---|---|
| 1 | **Monday review:** "How did last week go in my region?" | Power BI + Microsoft Copilot | Report on `sm_shoppulse`, shared to regional managers. Admin turns on Copilot; model prepared with clear names and descriptions. | Row security per state; no write access |
| 2 | **Late orders in Bavaria:** find the cause, flag orders | Power BI + Fabric App + data agent | Report button opens the app with the state filter; Ask ShopPulse sends the question to the agent. Flag button calls `udf_writeback` into SQL. | Agent runs as user; EXECUTE only; audit in temporal table |
| 3 | **Demand jump before Black Friday:** override the forecast | Power BI + Fabric App | Report shows forecast against actual; app saves the override to `wb.forecast_override`. The next scoring run uses it instead of the model. | Only planners get Execute; history kept |
| 4 | **Director asks in Teams:** "Which carrier is worst this month?" | Data agent + Microsoft 365 Copilot + Power BI | Publish the agent to the Agent Store and share it. The answer points to the report for detail. | Licence per user; same tenant; row security applies |
| 5 | **Sudden drop in warehouse picks** | Real-Time Dashboard + Activator + data agent + Fabric App | Activator watches the KQL function and sends the alert with an app link. Manager asks the agent (KQL source), then raises a ticket in the app. | Alert holds no personal data; only the duty role can raise tickets |

Scenario 3's write path and override rule exist in code. Scenario 5's alert was tested once; its app ticket does not exist.

## 6. Interview lines

- "Power BI shows, Copilot and the data agent explain, the app acts."
- "Security lives in the semantic model, not in each screen."
- "An agent can be read-only and still useful, because actions stay behind buttons with an audit trail."
- "My app runs on a snapshot today. Live access and row security are the next step." (Say this. Do not claim more.)

## Sources

- https://learn.microsoft.com/en-us/fabric/apps/overview
- https://learn.microsoft.com/en-us/fabric/apps/share-app
- https://learn.microsoft.com/en-us/fabric/apps/connectors
- https://learn.microsoft.com/en-us/fabric/apps/licensing
- https://learn.microsoft.com/en-us/power-bi/explore-reports/org-app-items
- https://learn.microsoft.com/en-us/fabric/security/service-admin-object-level-security
- https://learn.microsoft.com/en-us/fabric/data-science/data-agent-microsoft-365-copilot
