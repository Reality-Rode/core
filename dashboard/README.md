# RealityRode dashboard

The dashboard is a local React and Vite interface for inspecting organization-scoped pipeline data and editing reviewed proposals. The current routes and data boundaries are summarized in the [UI specification](../docs/ui-spec.md). Product direction and delivery order live in the [roadmap](../docs/roadmap.md).

## Start locally

Use Node 22 and run these commands from the repository root.

```bash
cd dashboard
npm install
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`. The app redirects the root path to `/o/default`. The organization selector changes the `/o/<org-id>` route and the data URL namespace.

## Data and editing

The Vite development server serves JSON and JSONL files from `dashboard/public/data`. The UI requests `/data/orgs/<org-id>/`. The [exporter](../packages/pipeline/src/pipeline/export_ui.py#L475-L492) writes default snapshots directly under `dashboard/public/data/` and named snapshots under `orgs/<org-id>/` there. From the repository root with the [Python environment](../README.md) active, export the default organization.

```bash
python -B -m pipeline.export_ui --org default
```

Use the named organization ID in place of `default` for its snapshots. The Vite server also exposes live workflow, experiment, organization and proposal endpoints. Knowledge and Studio edits are staged for review before promotion. Keep Vite on loopback. Organization selection filters the view and does not authenticate viewers. Snapshots can contain document text, traces and usage records. Do not publish generated data or distribute builds containing private snapshots.

The [Game Dev Studio pilot](../docs/plans/game-dev-studio.md) proposes build review and creative comparison. The existing Studio page edits organization definitions.
