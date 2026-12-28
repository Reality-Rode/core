# Changelist

## Summary

Add read-only Team and Workflow map views to Work in progress. Preview Engineering and Game Dev Studio separately from installed teams. The studio shows seven teammates and 21 two-way connections. Select a role to isolate its six links or switch to the sender matrix. The maps use the redesigned dashboard’s shared icons, blue roles, plum routes, violet policies and azure checks.

## Changes

- [`dashboard/src/pages/Workflow.tsx:L7`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/pages/Workflow.tsx#L7), [`dashboard/src/pages/Workflow.tsx:L303-L320`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/pages/Workflow.tsx#L303-L320) — Keep existing run and session links and render the map navigation independently of session availability.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L117`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamExplorer.tsx#L1-L117) — Keep the organization context separate from team selection and template previews. Preserve older example URLs.
- [`dashboard/src/components/TeamChart.tsx:L1-L130`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamChart.tsx#L1-L130) — Connect each handoff to the receiving role and show responsibilities, shared policies and restrictions.
- [`dashboard/src/components/DeliveryMap.tsx:L1-L133`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/DeliveryMap.tsx#L1-L133) — Trace ordered handoffs, review checks, return destinations, completion and recovery.
- [`dashboard/src/lib/teamMap.ts:L1-L71`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/teamMap.ts#L1-L71) — Project team membership and pair step-specific message grants after filtering.
- [`dashboard/src/lib/api.ts:L225-L228`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/api.ts#L225-L228) — Accept optional maps alongside older workflow snapshots.
- [`packages/pipeline/src/pipeline/team_maps.py:L1-L327`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/team_maps.py#L1-L327) — Build scoped maps and sanitize team names. Preserve managed message grants, legacy returns and unspecified permissions.
- [`packages/pipeline/src/pipeline/export_ui.py:L76-L97`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L76-L97), [`packages/pipeline/src/pipeline/export_ui.py:L573-L592`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L573-L592) — Project teams for the selected organization. Limit template previews and local settings to ordinary Default exports.
- [`packages/pipeline/tests/test_team_maps.py:L1-L215`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_maps.py#L1-L215) — Check directional grants, managed defaults, scoped roles, recovery and linked files.
- [`packages/pipeline/tests/test_team_map_export.py:L1-L146`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_map_export.py#L1-L146) — Verify organization isolation, override behavior, role membership, redaction and local team settings.
- [`docs/ui-spec.md:L12`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L12), [`docs/ui-spec.md:L25-L55`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L25-L55) — Explain how to explore both teams and distinguish definitions from run history.
- [`docs/roadmap.md:L23`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/roadmap.md#L23) — Record P11A and P11B scope and next steps.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/team-maps/CHANGELIST.md#L1) — Record verification and change scope.
- [`dashboard/src/components/ChannelMap.tsx:L1-L156`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/ChannelMap.tsx#L1-L156) — Show one-way and two-way permissions, per-direction limits, filters and a sender matrix.
- [`packages/knowledge/src/knowledge/org_schema.py:L84-L128`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/knowledge/src/knowledge/org_schema.py#L84-L128) — Validate optional team directories without adding runtime privileges.
- [`dashboard/scripts/teamMap.test.mjs:L1-L57`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/scripts/teamMap.test.mjs#L1-L57) — Cover shared roles, repeated steps, asymmetric message types and fully connected teams.
- [`.gitignore:L41`](https://github.com/Reality-Rode/core/blob/feat/team-maps/.gitignore#L41) — Keep the optional Default team directory local.
- [`dashboard/src/components/CommunicationGraph.tsx:L1-L85`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/CommunicationGraph.tsx#L1-L85) — Display dense communication paths as a selectable network with arrows for each permitted direction.
- [`templates/game-dev-studio/previews/game-delivery-collaborative.md:L1-L290`](https://github.com/Reality-Rode/core/blob/feat/team-maps/templates/game-dev-studio/previews/game-delivery-collaborative.md#L1-L290) — Define a display-only studio workflow with bounded messages between all seven roles and independent review obligations.
- [`packages/pipeline/tests/test_game_studio_org.py:L57-L70`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_game_studio_org.py#L57-L70) — Verify the example stays outside the installed organization.
- [`packages/pipeline/tests/test_workflow_engine.py:L299-L336`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_workflow_engine.py#L299-L336) — Exercise all 42 directions with synthetic offline peers while preserving the producer's assignment.
- [`dashboard/src/components/icons.tsx:L1-L160`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/icons.tsx#L1-L160) — Use the dashboard's shared stroke weight and accessibility defaults for workflow and studio icons.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/package.json#L8) — Run the team map checks alongside all dashboard suites in npm test.

## Why

Owners need to see who receives work and which teammates can communicate in either direction. Separating starter previews from the organization's teams makes membership explicit. This reusable studio example uses only starter roles and synthetic data. Other teams can explore the design without installing a workflow, changing their own policies or disclosing project data.

## Subsystem Impact

Named organizations can configure teams in org.yaml. Default supports an optional local data/teams.yaml. Teams filter the map only. The new studio example lives in previews, outside installed knowledge. Production execution still needs independent studio-specific checks and live peer support. No controller, default workflow, dependency or organization permission changes.

## Verification

- `npm test` passed all 50 dashboard tests. `npm run build` passed with the existing bundle-size advisory.
- `python -B -m pytest -q packages/pipeline/tests/test_workflow_engine.py packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_map_export.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_export_ui_redaction.py --tb=short` passed 49 tests.
- Verified the redesigned dashboard in the browser. All 21 studio connections, the six links for QA Tester and the 42 marked matrix cells remained intact. The original linear route and role inspection are still available.
- Exercised all 42 message directions in an offline engine test with no transfer of work ownership. Confirmed that named and overridden exports and new installations exclude the collaborative preview.
