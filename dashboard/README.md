# RealityRode dashboard

The dashboard is a local React and Vite interface for inspecting organization-scoped pipeline data and editing reviewed proposals. The current routes and data boundaries are summarized in the [UI specification](../docs/ui-spec.md). Product direction and delivery order live in the [roadmap](../docs/roadmap.md).

## Start locally

Use Node 22 and run these commands from the repository root.

```bash
cd dashboard
npm ci
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`. The app redirects the root path to `/o/default`. The organization selector changes the `/o/<org-id>` route and the data URL namespace.

## Update the dashboard

On page load, the local dashboard checks the official RealityRode Git remote for a newer release in the background. **Update Dashboard** appears when there is one. Save open drafts before confirming. The update moves the entire checkout to that release and reloads the page. Commit or stash local changes first. If dependencies changed, run `npm ci` in `dashboard`, repeat the `pip install` command from the [main README](../README.md#1-install-the-python-packages-once) and restart Vite.

Releases are tags such as `v0.1.0`. Previews such as `v1.0.0-rc.1` are not offered. The button works from a release checkout, or from a local `main` that the release can fast-forward. A `main` with newer commits than the latest release stays as it is until the next release. To follow `main` itself, use `git pull`.

Version 0.1.0 has an older check that never offers updates to a release checkout. [Update it with Git](../docs/claude-code.md#update) once.

Feature branches, other commits, static previews and read-only viewers skip the check. If Git or the remote is unavailable, you can keep using the dashboard.

## Inspect a result

Choose **Quality checks** and search for a description or an exact case ID. Open a result for the explanation, then expand **Technical details** to inspect its reference and evidence. To keep those fields visible, use **Data and settings** → **Keep technical details open**. See [examples and navigation](../docs/ui-spec.md) and [how the numbers are calculated](../docs/metrics.md).

Run `npm test` and `npm run build` from `dashboard` with Node 22.20 or a compatible Node 22 release supporting type stripping.

## Data and editing

The [live data service](server/liveDataPlugin.ts) reads organization records and refreshes its temporary export when the sources change. The UI requests `/data/orgs/<org-id>/`. Refresh Overview to request the latest available records.

For a separate snapshot, run the [exporter](../packages/pipeline/src/pipeline/export_ui.py) from the repository root with the [Python environment](../README.md) active. Choose a local directory outside the checkout and a different output directory for each organization. This command creates a snapshot for inspection. The live service reads the source records independently.

```bash
python -B -m pipeline.export_ui --org default --out ../output/dashboard/default
```

Use the relevant organization ID in both arguments for a named organization. The Vite server also exposes live workflow, experiment, organization and proposal endpoints. Knowledge and Studio edits are staged for review before promotion. Keep Vite on loopback. To approve proposals from a phone, use the separate [phone page](../docs/phone-approvals.md) instead of opening Vite to the network. Organization selection filters the view and does not authenticate viewers. Snapshots can contain document text, traces and usage records. Do not publish generated data or distribute builds containing private snapshots.

The [Game Dev Studio pilot](../docs/plans/game-dev-studio.md) proposes build review and creative comparison. The existing Studio page edits organization definitions.
