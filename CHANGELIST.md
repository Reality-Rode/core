# Changelist

## Summary

Add read-only Team and Workflow map views with separate Engineering and Game Dev Studio template previews. Organizations can group active roles and complete workflows into teams. Connected arrows show task handoffs. A separate communication map and sender matrix show configured message directions and limits.

## Changes

- [`dashboard/src/pages/Workflow.tsx:L270-L287`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/pages/Workflow.tsx#L270-L287) — Keep existing run and session links and render the map navigation independently of session availability.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L113`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamExplorer.tsx#L1-L113) — Keep the organization context separate from team selection and template previews. Preserve older example URLs.
- [`dashboard/src/components/TeamChart.tsx:L1-L129`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamChart.tsx#L1-L129) — Connect each handoff to the receiving role and show responsibilities, shared policies and restrictions.
- [`dashboard/src/components/DeliveryMap.tsx:L1-L132`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/DeliveryMap.tsx#L1-L132) — Trace ordered handoffs, review checks, return destinations, completion and recovery.
- [`dashboard/src/lib/teamMap.ts:L1-L70`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/teamMap.ts#L1-L70) — Project team membership and pair step-specific message grants after filtering.
- [`dashboard/src/lib/api.ts:L193-L196`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/api.ts#L193-L196) — Accept optional maps alongside older workflow snapshots.
- [`packages/pipeline/src/pipeline/team_maps.py:L1-L306`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/team_maps.py#L1-L306) — Build scoped maps and sanitize team names. Preserve managed message grants, legacy returns and unspecified permissions.
- [`packages/pipeline/src/pipeline/export_ui.py:L74-L95`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L74-L95), [`packages/pipeline/src/pipeline/export_ui.py:L519-L536`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L519-L536) — Project teams for the selected organization. Limit template previews and local settings to ordinary Default exports.
- [`packages/pipeline/tests/test_team_maps.py:L1-L191`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_maps.py#L1-L191) — Check directional grants, managed defaults, scoped roles, recovery and linked files.
- [`packages/pipeline/tests/test_team_map_export.py:L1-L143`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_map_export.py#L1-L143) — Verify organization isolation, override behavior, role membership, redaction and local team settings.
- [`docs/ui-spec.md:L15`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L15), [`docs/ui-spec.md:L25-L51`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L25-L51) — Explain how to explore both teams and distinguish definitions from run history.
- [`docs/roadmap.md:L23`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/roadmap.md#L23) — Record P11A and P11B scope and next steps.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/team-maps/CHANGELIST.md#L1) — Record verification and change scope.
- [`dashboard/src/components/ChannelMap.tsx:L1-L140`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/ChannelMap.tsx#L1-L140) — Show one-way and two-way permissions, per-direction limits, filters and a sender matrix.
- [`dashboard/src/components/shell.tsx:L73-L80`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/shell.tsx#L73-L80) — Clear workflow selections when switching organizations.
- [`packages/knowledge/src/knowledge/org_schema.py:L84-L128`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/knowledge/src/knowledge/org_schema.py#L84-L128) — Validate optional team directories without adding runtime privileges.
- [`dashboard/scripts/teamMap.test.mjs:L1-L57`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/scripts/teamMap.test.mjs#L1-L57) — Cover shared roles, repeated steps, asymmetric message types and fully connected teams.
- [`.github/workflows/ci.yml:L164`](https://github.com/Reality-Rode/core/blob/feat/team-maps/.github/workflows/ci.yml#L164) — Run the map tests in the dashboard job.
- [`.gitignore:L41`](https://github.com/Reality-Rode/core/blob/feat/team-maps/.gitignore#L41) — Keep the optional Default team directory local.

## Why

Owners need to see who receives work and which teammates can communicate in either direction. Separating starter previews from the organization's teams makes membership explicit.

## Subsystem Impact

Named organizations can configure teams in org.yaml. The manifest-free Default organization supports an optional local data/teams.yaml. Teams filter the map only. Existing authority, templates, execution, run history and dependencies stay unchanged.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_map_export.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_export_ui_redaction.py packages/pipeline/tests/test_live_export_perf.py` passed 29 tests.
- From dashboard, `node --experimental-strip-types --test scripts/shadowing.test.mjs scripts/teamMap.test.mjs` passed 10 tests. `npm run build` passed with the existing bundle-size advisory.
- Chromium checked Engineering and Game Dev Studio at 808 and 390 pixels, including four directed grants, three rework paths, old preview links and matrix navigation. A separate fixture checked two teams sharing a role and opposite directions for questions and answers.
