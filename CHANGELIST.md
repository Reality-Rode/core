# Changelist

## Summary

Add read-only organization and workflow maps to the Workflow page. Inspect the selected organization's roles or explore the Engineering and Game Dev Studio starters. Switch between a role and its handoff without starting a run.

## Changes

- [`dashboard/src/pages/Workflow.tsx:L270-L287`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/pages/Workflow.tsx#L270-L287) — Keep existing run and session links and render the map navigation independently of session availability.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L84`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamExplorer.tsx#L1-L84) — Select the team, workflow definition and role using shareable URLs.
- [`dashboard/src/components/TeamChart.tsx:L1-L93`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/TeamChart.tsx#L1-L93) — Connect roles to workflows and inspect responsibilities, output, shared policies and restrictions.
- [`dashboard/src/components/DeliveryMap.tsx:L1-L135`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/components/DeliveryMap.tsx#L1-L135) — Trace ordered handoffs, review checks, return destinations, completion and recovery.
- [`dashboard/src/lib/teamMap.ts:L1-L12`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/teamMap.ts#L1-L12) — Define the map contract and display names.
- [`dashboard/src/lib/api.ts:L193-L196`](https://github.com/Reality-Rode/core/blob/feat/team-maps/dashboard/src/lib/api.ts#L193-L196) — Accept optional maps alongside older workflow snapshots.
- [`packages/pipeline/src/pipeline/team_maps.py:L1-L262`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/team_maps.py#L1-L262) — Build current role and workflow definitions with role scoping, legacy rework and managed check metadata.
- [`packages/pipeline/src/pipeline/export_ui.py:L74-L94`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L74-L94), [`packages/pipeline/src/pipeline/export_ui.py:L518-L531`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/src/pipeline/export_ui.py#L518-L531) — Include scoped maps in workflow snapshots. Only default, non-overridden exports include starter examples.
- [`packages/pipeline/tests/test_team_maps.py:L1-L157`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_maps.py#L1-L157) — Verify both starter teams, scoped roles, recovery, validity and linked document exclusion.
- [`packages/pipeline/tests/test_team_map_export.py:L1-L39`](https://github.com/Reality-Rode/core/blob/feat/team-maps/packages/pipeline/tests/test_team_map_export.py#L1-L39) — Check example isolation across default, named and overridden snapshots.
- [`docs/ui-spec.md:L15`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L15), [`docs/ui-spec.md:L25-L34`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/ui-spec.md#L25-L34) — Explain how to explore both teams and distinguish definitions from run history.
- [`docs/roadmap.md:L23`](https://github.com/Reality-Rode/core/blob/feat/team-maps/docs/roadmap.md#L23) — Record P11A and P11B scope and next steps.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/team-maps/CHANGELIST.md#L1) — Record verification and change scope.

## Why

An owner should be able to see who handles each step, what the next person expects and where findings go before deciding whether to adopt a starter team.

## Subsystem Impact

Read-only views reuse the scoped workflow export. No template, permission, runtime, model or dependency changes. Workflow membership is shown without inferring reporting lines. Live execution overlays and editing remain future work.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_map_export.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_export_ui_redaction.py packages/pipeline/tests/test_live_export_perf.py` passed 18 tests.
- From dashboard, `node --experimental-strip-types --test scripts/shadowing.test.mjs` passed six checks. `npm run build` passed with an existing bundle-size advisory.
- Chromium checked the dashboard at 1440 and 390 pixels. Selecting QA Tester carried over to Game Delivery, three rework paths pointed to the producer, and the Engineering managed workflow and recorded run picker loaded. A synthetic organization with no workflows still showed its role inspector.
