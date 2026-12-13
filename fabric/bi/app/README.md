# ShopPulse Fabric App (#161)

Animated operations app (Rayfin): live floor with trucks and warehouses, risk orders, forecast and reorder.
It shows **sample data exported from Dev Gold**. Write-back is **demo only** until the settings below are filled in.

## Real saves (write-back)

The browser calls `udf_writeback` (`shoppulse-data-dev`) with the signed-in user's token. Needed once:

1. An Entra app registration, platform **single-page application**, redirect URIs `http://localhost:5173` and the
   hosted app URL; delegated permission **Power BI Service > UserDataFunction.Execute.All**.
2. Copy `packages/frontend/.env.example` to `.env.development.local`, fill it in and test with `npm run dev`.
   Copy the same to `.env.production.local` and redeploy. (`.env.local` is rewritten by `rayfin env`.)
3. The user needs Execute on the function and the `wb_writer` role in `sqldb_shop` (PR #168).

Not yet proven: the invoke call and the sign-in popup from the hosted app. Saved rows reach Gold after
`nb_gold_load_wb`; the figures in the app are a sample and do not change.

## Run locally

```sh
cd fabric/bi/app
npm install
npm run dev      # http://localhost:5173
npm test
```

Refresh the sample data (from the repo root): `python fabric/bi/app/tools/export_fixtures.py infra/secrets/sp-agent-bi.env`

## Deploy (by hand, needs a user sign-in)

The Rayfin CLI does not support service principals, and the app is outside CI (accepted in #161).
The workspace needs the Fabric Apps tenant setting on and its capacity running.

```sh
cd fabric/bi/app
npx rayfin login
npx rayfin up --workspace shoppulse-feat-bi
```

## What is real and what is illustrative

| Real (Dev Gold) | Illustrative |
|---|---|
| Warehouse names, KPIs, order and stock counts | Workers, conveyor, dock truck |
| Parcels per warehouse, carrier, week and Bundesland | A "truck" (that grouping), its route order and speed |
| Late-risk scores, forecast, reorder list (last batch run) | Map outline; helper characters (fixed text, not AI) |

Warehouse and carrier events are simulated (see the root README). Parcels without a carrier are not drawn.
Submitting runs rule checks in the browser; no model is scored or trained.

## Next

- Live data: the app has no sign-in or Rayfin client code yet. Add the template's auth and client, run
  `npx rayfin connector add --type fabric-semanticmodel` for `sm_shoppulse` (signed-in user), and map DAX results
  to `src/data/types.ts`. The counts shown today come from SQL on Gold, not from the model.
- Write-back (DE1 follow-up): `changed_by` uses `PreferredUsername`, which is mutable; `Oid` is the verified id.

## Pages (2026-12-13)

Executive Overview, Delivery Tracking, Products & Inventory, Business Operations, Decision Workspace.
Light and dark, filters, CSV export, and **Ask ShopPulse**: typed or ready-made questions, matched by rules in the browser (`data/ask.ts`) and answered from the app data. No language model and no server.
How the platform around it is connected: [ARCHITECTURE.md](ARCHITECTURE.md).
