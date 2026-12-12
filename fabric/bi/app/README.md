# ShopPulse Fabric App (#161)

Animated operations app (Rayfin): live floor with trucks and warehouses, risk orders, forecast and reorder.
Today it shows **sample data exported from Dev Gold** and write-back is in **demo mode** (nothing is saved).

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
- Write-back: replace `demoWriteBack` in `packages/frontend/src/data/writeback.ts` with a client of the User Data
  Function (DE1). It needs database permissions for the function's identity (DE2).
