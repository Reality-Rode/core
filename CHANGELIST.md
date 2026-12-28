# Changelist

## Summary

Add read-only Team and Workflow map views with separate Engineering and Game Dev Studio template previews. Organizations can group active roles and complete workflows into teams. Connected arrows show task handoffs. A separate communication map and sender matrix show configured message directions and limits. The Game Dev Studio preview now features all seven teammates with 21 two-way connections. Select any role to isolate its six links.

## Changes

- [`dashboard/src/pages/Workflow.tsx:L270-L287`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/pages/Workflow.tsx#L270-L287) — Keep existing run and session links and render the map navigation independently of session availability.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L116`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamExplorer.tsx#L1-L116) — Keep the organization context separate from team selection and template previews. Preserve older example URLs.
- [`dashboard/src/components/TeamChart.tsx:L1-L129`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamChart.tsx#L1-L129) — Connect each handoff to the receiving role and show responsibilities, shared policies and restrictions.
- [`dashboard/src/components/DeliveryMap.tsx:L1-L132`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/DeliveryMap.tsx#L1-L132) — Trace ordered handoffs, review checks, return destinations, completion and recovery.
- [`dashboard/src/lib/teamMap.ts:L1-L71`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/teamMap.ts#L1-L71) — Project team membership and pair step-specific message grants after filtering.
- [`dashboard/src/lib/api.ts:L193-L196`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/api.ts#L193-L196) — Accept optional maps alongside older workflow snapshots.
- [`packages/pipeline/src/pipeline/team_maps.py:L1-L327`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/team_maps.py#L1-L327) — Build scoped maps and sanitize team names. Preserve managed message grants, legacy returns and unspecified permissions.
- [`packages/pipeline/src/pipeline/export_ui.py:L74-L95`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L74-L95), [`packages/pipeline/src/pipeline/export_ui.py:L519-L536`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L519-L536) — Project teams for the selected organization. Limit template previews and local settings to ordinary Default exports.
- [`packages/pipeline/tests/test_team_maps.py:L1-L215`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_maps.py#L1-L215) — Check directional grants, managed defaults, scoped roles, recovery and linked files.
- [`packages/pipeline/tests/test_team_map_export.py:L1-L146`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_map_export.py#L1-L146) — Verify organization isolation, override behavior, role membership, redaction and local team settings.
- [`docs/ui-spec.md:L15`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L15), [`docs/ui-spec.md:L25-L55`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L25-L55) — Explain how to explore both teams and distinguish definitions from run history.
- [`docs/roadmap.md:L23`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/roadmap.md#L23) — Record P11A and P11B scope and next steps.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/team-maps/CHANGELIST.md#L1) — Record verification and change scope.
- [`dashboard/src/components/ChannelMap.tsx:L1-L155`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/ChannelMap.tsx#L1-L155) — Show one-way and two-way permissions, per-direction limits, filters and a sender matrix.
- [`dashboard/src/components/shell.tsx:L73-L80`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/shell.tsx#L73-L80) — Clear workflow selections when switching organizations.
- [`packages/knowledge/src/knowledge/org_schema.py:L84-L128`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/knowledge/src/knowledge/org_schema.py#L84-L128) — Validate optional team directories without adding runtime privileges.
- [`dashboard/scripts/teamMap.test.mjs:L1-L57`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/scripts/teamMap.test.mjs#L1-L57) — Cover shared roles, repeated steps, asymmetric message types and fully connected teams.
- [`.github/workflows/ci.yml:L164`](https://github.com/Reality-Rode/core/blob/feat/team-maps/.github/workflows/ci.yml#L164) — Run the map tests in the dashboard job.
- [`.gitignore:L41`](https://github.com/Reality-Rode/core/blob/feat/team-maps/.gitignore#L41) — Keep the optional Default team directory local.
- [`dashboard/src/components/CommunicationGraph.tsx:L1-L84`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/CommunicationGraph.tsx#L1-L84) — Display dense communication paths as a selectable network with arrows for each permitted direction.
- [`templates/game-dev-studio/previews/game-delivery-collaborative.md:L1-L290`](https://github.com/Reality-Rode/core/blob/feat/team-maps/templates/game-dev-studio/previews/game-delivery-collaborative.md#L1-L290) — Define a display-only studio workflow with bounded messages between all seven roles and independent review obligations.
- [`packages/pipeline/tests/test_game_studio_org.py:L57-L70`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_game_studio_org.py#L57-L70) — Verify the example stays outside the installed organization.
- [`packages/pipeline/tests/test_workflow_engine.py:L299-L336`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_workflow_engine.py#L299-L336) — Exercise all 42 directions with synthetic offline peers while preserving the producer's assignment.

## Why

Owners need to see who receives work and which teammates can communicate in either direction. Separating starter previews from the organization's teams makes membership explicit. This reusable studio example uses only starter roles and synthetic data. Other teams can explore the design without installing a workflow, changing their own policies or disclosing project data.

## Subsystem Impact

Named organizations can configure teams in org.yaml. Default supports an optional local data/teams.yaml. Teams filter the map only. The new studio example lives in previews, outside installed knowledge. Production execution still needs independent studio-specific checks and live peer support. No controller, default workflow, dependency or organization permission changes.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_map_export.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_export_ui_redaction.py packages/pipeline/tests/test_live_export_perf.py` passed 29 tests.
- From dashboard, `node --experimental-strip-types --test scripts/shadowing.test.mjs scripts/teamMap.test.mjs` passed 10 tests. `npm run build` passed with the existing bundle-size advisory.
- Chromium checked Engineering and Game Dev Studio at 808 and 390 pixels, including four directed grants, three rework paths, old preview links and matrix navigation. A separate fixture checked two teams sharing a role and opposite directions for questions and answers.
- `python -B -m pytest -q packages/pipeline/tests/test_workflow_engine.py packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_map_export.py` passed 41 checks. The studio graph showed 21 connections, six per selected role, 42 granted matrix cells, and access to the original handoffs.
