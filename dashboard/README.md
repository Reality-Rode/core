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

## Phone access on a trusted LAN

Follow the [dashboard hosting policy](../knowledge/policy-dashboard-lan.md). Keep the desktop server running. In a second terminal in `dashboard`, run `npm run dev:lan -- <private-IPv4>` using the PC's current trusted address. For example, if the PC uses `192.168.1.20`, open `http://192.168.1.20:5174/o/default` from a phone on the same network. Use the page selector on narrow screens.

The companion binds only that address on an attached private IPv4 subnet with a /24 through /30 mask. **Every device on that subnet can read the default organization's dashboard over unencrypted HTTP**, including notes, proposals, usage and traces. Use it only on an owner-confirmed trusted network. Keep it off guest or shared networks. Leave firewall and router settings unchanged. The desktop hosts editing and workflow controls.

The phone viewer builds the interface in memory on startup and reads live reports from the desktop. Restart it after interface updates. Check the overview and Economics on both devices. A LAN request for `/api/orgs/default/author/providers` should return 404 and a POST should return 405. Stop the viewer with Ctrl+C before switching networks or stopping the desktop server.

## Data and editing

The Vite development server serves JSON and JSONL files from `dashboard/public/data`. The UI requests `/data/orgs/<org-id>/`. The [exporter](../packages/pipeline/src/pipeline/export_ui.py#L475-L492) writes default snapshots directly under `dashboard/public/data/` and named snapshots under `orgs/<org-id>/` there. From the repository root with the [Python environment](../README.md) active, export the default organization.

```bash
python -B -m pipeline.export_ui --org default
```

Use the named organization ID in place of `default` for its snapshots. The Vite server also exposes live workflow, experiment, organization and proposal endpoints. Knowledge and Studio edits are staged for review before promotion. Keep Vite on loopback. Organization selection filters the view and does not authenticate viewers. Snapshots can contain document text, traces and usage records. Do not publish generated data or distribute builds containing private snapshots.

The [Game Dev Studio pilot](../docs/plans/game-dev-studio.md) proposes build review and creative comparison. The existing Studio page edits organization definitions.
