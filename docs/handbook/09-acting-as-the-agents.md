# After the Azure subscription ends: working as the six agents

Written 2026-12-20. Role details come from `.claude/agents/*.md` on `dev` (commit `ae93a06`). Re-read those files when you ask for work; they are the source.

## What stays and what goes

| Stays (in git, on your laptop) | Goes when the subscription and capacity end |
|---|---|
| All code, contracts, notebooks, model, reports, app, tests | Every Fabric workspace and item, and the data in them |
| Role files, `SPEC.md`, `CLAUDE.md`, this handbook | Trained ML models, MLflow runs, the data agent as published |
| GitHub issues, PRs, history | Service principals and Key Vault, if the tenant is closed |
| `fixtures.json` (app sample data) | Deploys, ML runs, data-agent answers, anything "tested in the feature workspace" |

So after the end I can still **write and review** as every role. I can **not** deploy or prove anything in Fabric until you have a new tenant (follow `02-rebuild-guide.md`).

## How to ask

Open a Claude Code session in the repo and write:

> Act as DE2. Read `.claude/agents/de2-modeler.md`, `SPEC.md` and `CLAUDE.md`. Task: ...

Use the model written in the role file: Opus for the Manager, Sonnet for the rest. One role per task, so the path rules stay clear.

## The roles

| Role | Model | Owns | Can still do without Fabric | Needs a Fabric workspace |
|---|---|---|---|---|
| **Manager** | Opus | CI/CD, workflows, integration tests, releases, review of every PR, contract approval | Triage into issues, review PRs, write release notes, edit workflows, run local tests | Deploys, integration tests, release evidence |
| **DE1** (pipelines) | Sonnet | `generator/`, ingest, Silver, Gold loads, eventstreams, pipelines, write-back function, `tests/pipelines` | Write and unit-test code; the generator can run locally | Running notebooks, idempotency and row-count evidence |
| **DE2** (modelling) | Sonnet | Contracts, DDL notebooks, `sql/`, `docs/data-model.md`, `tests/contracts` | Write and validate contracts; regenerate DDL notebooks; contract tests | Deployed-schema check, PK and FK queries |
| **BI** | Sonnet | Semantic model, reports, real-time dashboard, DAX tests, report guide, the app | Edit TMDL and report files; build and test the app locally on its snapshot | Refresh, "View as", DAX-versus-SQL test, screenshots from a workspace |
| **Data scientist** | Sonnet | `nb_ml_*`, `nb_eda_*`, model cards, insights | Write code, update model cards | Training and scoring (MLflow needs Fabric), metrics |
| **AI engineer** | Sonnet | `fabric/ai`, `docs/ai`, `tests/ai` | Write code, edit data-agent instructions and example queries | All AI functions, the data agent, embeddings (paid F2) |

## Rules that stay in force

- Read `SPEC.md` and `CLAUDE.md` first; stay inside the role's paths.
- Contract first: DE2 writes, the Manager approves, then DE1 loads. Say which role is acting, and do not mix roles in one change.
- Branch `<agent>/<issue>-<name>` from `dev`, small commits, PR with `Closes #n`. You merge and approve Prod.
- No secrets in files. Never delete data.
- **Honesty rule:** with no Fabric, every PR says "written and unit-tested locally, not run in Fabric". Nothing is described as working until it has run.

## What I can't carry over

- The Office app's live agents, which ran through your own subscription and sign-in. Sessions with me replace it, and you steer.
- Anything needing your sign-in: Azure, Fabric portal steps, `rayfin`, ML items made by hand, data agent publishing, Activator rules.

## Back up before the subscription ends

Check each, in this order.

| Item | Why | Where it is now |
|---|---|---|
| **Push this handbook** | Untracked at the time of writing | `docs/handbook` in the shared checkout |
| Push the Office diagram change | Uncommitted | `shoppulse-office\web\app.js` |
| Lineage tool | Local commits only | `C:\Users\buvan\Projects\shoppulse-lineage` |
| Local branch `int/phase6-test` | 11 commits not on `dev`, no copy on GitHub (checked 2026-12-20). `git push origin int/phase6-test` keeps it, or delete it if it is obsolete | your local clone |
| Local branch `bi/97-forecast-risk` | 1 commit not on `dev`, but a copy is on GitHub | already safe |
| Key Vault secrets | The pseudonym salts must not be regenerated, or every customer pseudonym changes; the Nebius key and model name | the project's Key Vault (read them yourself; never paste into chat) |
| Kaggle token, Olist raw data | Needed to rebuild the data | `infra/.env`, `generator/data/raw` |
| Tenant, app registration and capacity notes | The values step 2 of the rebuild guide changes | your own notes |
| Hand-made items list | Not in git: ML experiments and models, Activator rules, mail connection, OneLake roles, `lh_ai` contents, published data agent | `02-rebuild-guide.md`, `docs/cicd.md` |
| Recordings and screenshots | The demo is only in these once the workspaces are gone | video folders |

`infra/secrets/*.env` belong to the old tenant's identities; they will not work in a new tenant, so they do not need to be kept for reuse.

## What happens to identities, Key Vault and capacity

Entra ID and the Azure subscription are separate. Written 2026-12-20 from general knowledge, **not checked against Microsoft's pages**: confirm the starred rows in the Azure portal before relying on them.

| Item | After the subscription ends |
|---|---|
| Entra tenant, agent identities (`sp-agent-*`), app registrations | Probably stay, because the tenant is not part of the subscription (*) |
| Azure role assignments for those identities | Lost, because they are attached to subscription resources |
| Key Vault and its secrets | Lost. A cancelled subscription usually keeps resources about 90 days, then deletes them (*) |
| Paid F capacity (the AI workspaces) | Gone, because it is an Azure resource |
| Fabric trial capacity | Independent of the subscription. Ends on its own, around late January 2027 (*) |
| Workspace content (data, ML models, data agent, hand-made items) | Unusable once no capacity exists |
| GitHub code, issues, PRs | Stay |

- The identities' secrets sit in `infra/secrets/*.env`. Without a capacity and workspace role assignments they have nothing to sign in to. A new tenant needs new identities, so nothing has to be saved except the Key Vault values.
- Read the pseudonym salts out of Key Vault and keep them privately. They cannot be regenerated without changing every customer pseudonym. Never paste them into chat or files.
- Workspaces can be moved between the trial and the paid F capacity. Use the paid F capacity only for tests that need it (the data agent needs F2 or higher) while the subscription is alive, then move the workspaces back or pause it.

## First request in a new tenant

Say: "Act as the Manager. We have a new tenant. Follow `docs/handbook/02-rebuild-guide.md` step by step, stop at every step that needs my sign-in, and note every place the guide was wrong." Then fix the guide while it is fresh.
