# RealityRode dashboard

Product UI. Screens show **exported pipeline data only**. Empty states if JSON is missing.

## Run

Node 22.

```bash
cd dashboard
npm install
npm run dev
```

http://localhost:5173

## Data

From repo root:

```bash
python -m pipeline.export_ui
```

Writes `dashboard/public/data/{metrics,agents,traces,knowledge,evals}.json`.

The product UI is `dashboard/` only.
