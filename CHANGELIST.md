## Summary

Studio now asks how a workflow will run before generating its definition. A local session needs an ordered role list. A managed workflow includes controller checks and requires an authorized operator.

## Changes

- [`dashboard/src/pages/Studio.tsx:L42-L1776`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/pages/Studio.tsx#L42-L1776) Require a unique ID and execution mode, generate the corresponding source, and invalidate stale previews.
- [`dashboard/src/components/SessionWorkflowSteps.tsx:L1-L52`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/components/SessionWorkflowSteps.tsx#L1-L52) Let users choose and reorder local handoffs, including repeat roles. Show the fixed Game Delivery order read-only.
- [`dashboard/src/components/WorkflowEditor.tsx:L6-L181`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/components/WorkflowEditor.tsx#L6-L181) Render the appropriate editor and verify the server’s interpretation before accepting a draft.
- [`dashboard/src/components/WorkflowRouteEditor.tsx:L189-L204`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/components/WorkflowRouteEditor.tsx#L189-L204) Mark required handoff fields and flag missing values.
- [`dashboard/src/components/WorkflowChannelEditor.tsx:L74-L115`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/components/WorkflowChannelEditor.tsx#L74-L115) Require valid message and retry limits.
- [`dashboard/src/lib/workflowDraft.ts:L30-L93`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/lib/workflowDraft.ts#L30-L93) Validate session and managed inputs separately and describe each execution mode.
- [`dashboard/src/lib/api.ts:L551-L774`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/src/lib/api.ts#L551-L774) Carry team and creation intent through workflow review and staging.
- [`dashboard/scripts/workflowDraft.test.mjs:L4-L131`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/dashboard/scripts/workflowDraft.test.mjs#L4-L131) Cover mode mismatch, invalid inputs and scoped requests.
- [`packages/pipeline/src/pipeline/authoring.py:L320-L1454`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/packages/pipeline/src/pipeline/authoring.py#L320-L1454) Prevent new workflow ID collisions and preserve creation and team constraints through promotion.
- [`packages/pipeline/src/pipeline/workflow_draft.py:L1-L411`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/packages/pipeline/src/pipeline/workflow_draft.py#L1-L411) Validate both formats, the active roster and Game Delivery constraints using the same rules for visual and source edits. Accept flow-style mappings for raw proposals while reserving block-style source spans for visual edits.
- [`packages/pipeline/tests/test_authoring.py:L441-L560`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/packages/pipeline/tests/test_authoring.py#L441-L560) Exercise raw YAML, duplicate IDs, stale team membership, promotion and downgrade protection.
- [`packages/pipeline/tests/test_workflow_draft.py:L106-L188`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/packages/pipeline/tests/test_workflow_draft.py#L106-L188) Test session round trips, invalid roles, specialist directory bounds and fixed game step order.
- [`docs/ui-spec.md:L59-L116`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/docs/ui-spec.md#L59-L116) Explain mode selection, handoffs, team assignment and operator requirements.
- [`CHANGELIST.md:L1-L36`](https://github.com/Reality-Rode/core/blob/fix/studio-workflow-inputs-4205/CHANGELIST.md#L1-L36) Record the implementation and verification for this change.

## Why

The editor always emitted schema version 2, even for a workflow named with a local suffix. Users discovered the operator requirement only when starting work. Explicit mode selection and validation catch mistakes while the draft can still be corrected.

## Subsystem Impact

Studio generates required fields and checks the reviewed source. The authoring service checks input again on staging and promotion. New team drafts retain the selected roster. Runtime permissions, team assignments, existing definitions and controller authorization remain unchanged.

## Verification

- `python -B -m pytest -q --tb=line packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_workflow_draft.py packages/pipeline/tests/test_workflow_spec.py packages/pipeline/tests/test_team_admission.py` passed 93 tests with the worktree package sources on PYTHONPATH.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_assignment_blockers.py packages/pipeline/tests/test_workflow_provider_api.py packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_workflow_draft.py` passed 84 tests after correcting the five initial CI failures on JSON frontmatter.
- In `dashboard`, `npm test` passed 218 tests on Node 24 and `npm run build` succeeded.
- In an isolated Studio browser session, an empty role list and a blank role blocked validation. A two-role session produced unversioned YAML. A managed step with no role or output contract blocked validation.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
