# Changelist

## Summary

P11C adds a read-only run overlay to Work in progress. Choose a run on a team or workflow map, follow its current step, inspect attempts and open the corresponding history. The dashboard shows recorded message totals separately from current permissions.

## Changes

- [`dashboard/src/pages/Workflow.tsx:L130-L156`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/pages/Workflow.tsx#L130-L156), [`dashboard/src/pages/Workflow.tsx:L197-L205`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/pages/Workflow.tsx#L197-L205), [`dashboard/src/pages/Workflow.tsx:L258-L265`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/pages/Workflow.tsx#L258-L265), [`dashboard/src/pages/Workflow.tsx:L330-L335`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/pages/Workflow.tsx#L330-L335) — Link a matching history entry to the map, remove placeholder sessions and handle refresh errors.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L147`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/components/TeamExplorer.tsx#L1-L147) — Scope selections to a definition and organization, follow the active step and retain explicit inspections.
- [`dashboard/src/components/ExecutionBar.tsx:L1-L129`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/components/ExecutionBar.tsx#L1-L129) — Search sessions, switch runs and show snapshot age, pause guidance, pending checks and attempts.
- [`dashboard/src/components/TeamChart.tsx:L1-L137`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/components/TeamChart.tsx#L1-L137) — Annotate team roles and the inspector with recorded progress.
- [`dashboard/src/components/DeliveryMap.tsx:L1-L137`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/components/DeliveryMap.tsx#L1-L137) — Show per-step outcomes and revisions along the handoff route.
- [`dashboard/src/components/ChannelMap.tsx:L1-L183`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/components/ChannelMap.tsx#L1-L183) — Show traffic in each direction and keep historical messages visible when grants change.
- [`dashboard/src/lib/teamMap.ts:L5-L18`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/teamMap.ts#L5-L18), [`dashboard/src/lib/teamMap.ts:L32-L35`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/teamMap.ts#L32-L35) — Index message counts independently of permissions and distinguish zero from unavailable history.
- [`dashboard/src/lib/execution.ts:L1-L156`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/execution.ts#L1-L156) — Match managed runs to ordered steps and limit legacy positions to evidence in each session.
- [`dashboard/src/lib/api.ts:L225-L234`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/api.ts#L225-L234), [`dashboard/src/lib/api.ts:L294-L299`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/api.ts#L294-L299), [`dashboard/src/lib/api.ts:L336-L341`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/api.ts#L336-L341) — Type the snapshot additions and support cancellation on organization-scoped reads.
- [`dashboard/src/lib/useWorkflowSnapshot.ts:L1-L30`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/useWorkflowSnapshot.ts#L1-L30) — Connect refresh and visibility changes to the page lifecycle.
- [`dashboard/src/lib/workflowSnapshot.ts:L1-L95`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/workflowSnapshot.ts#L1-L95) — Serialize refreshes, pause when hidden and retain good data on failure.
- [`dashboard/src/lib/workflowPause.ts:L1-L27`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/src/lib/workflowPause.ts#L1-L27) — Share pause explanations between maps and history.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/package.json#L8) — Register dashboard tests.
- [`dashboard/scripts/execution.test.mjs:L1-L175`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/scripts/execution.test.mjs#L1-L175) — Cover reused roles, missing records, attempts, status and source isolation.
- [`dashboard/scripts/workflowRefresh.test.mjs:L1-L109`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/scripts/workflowRefresh.test.mjs#L1-L109) — Check scoping, failed refreshes, serial polling and cleanup.
- [`dashboard/scripts/teamMap.test.mjs:L58-L71`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/dashboard/scripts/teamMap.test.mjs#L58-L71) — Verify directional totals, message filters and unavailable counts.
- [`packages/pipeline/src/pipeline/export_ui.py:L578`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/src/pipeline/export_ui.py#L578) — Timestamp the workflow snapshot.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L33-L66`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/src/pipeline/role_injection_export.py#L33-L66), [`packages/pipeline/src/pipeline/role_injection_export.py:L154`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/src/pipeline/role_injection_export.py#L154) — Aggregate recorded messages using the run’s declared routes, public step identifiers and supported types.
- [`packages/pipeline/tests/test_team_map_export.py:L35`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/tests/test_team_map_export.py#L35) — Check the export timestamp.
- [`packages/pipeline/tests/test_workflow_trace.py:L12-L32`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/tests/test_workflow_trace.py#L12-L32), [`packages/pipeline/tests/test_workflow_trace.py:L151-L205`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/packages/pipeline/tests/test_workflow_trace.py#L151-L205) — Exercise a managed message, redaction, missing history and undeclared traffic.
- [`docs/roadmap.md:L23`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/docs/roadmap.md#L23) — Record the P11C milestone and leave edit validation next.
- [`docs/ui-spec.md:L39-L47`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/docs/ui-spec.md#L39-L47) — Explain run selection, refresh behavior and evidence limits.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/live-workflow-map/CHANGELIST.md#L1) — Document scope, impact and verification.

## Why

An owner needs to see where delivery stopped, what a retry changed and whether teammates actually communicated. A definition alone shows what could happen. The overlay ties those questions to a selected record and keeps example teams separate.

## Subsystem Impact

The workflow snapshot gains an export time and aggregate counts by step pair and message type. The existing organization-scoped endpoint serves the map. No new dependencies, control actions, policy changes or message bodies are introduced. Managed runs require matching ordered steps and roles. Older sessions can only establish their recorded position and completion flag. Static exports update when regenerated.

## Verification

- Dashboard test suite passed all 60 tests. The production build passed with the existing chunk size advisory.
- Pipeline workflow trace, team map, export, redaction and export performance suites passed all 35 tests.
- Chromium checked a real local session, search and history links at 808 px and phone layout at 390 px. A controlled managed snapshot covered pause guidance, multiple attempts, following, refresh failure and recovery, matrix filtering and removed grants.
- Independent code and security reviews passed after correcting inferred legacy step statuses and visibility of historical counts.
