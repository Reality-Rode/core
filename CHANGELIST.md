# Changelist

## Summary

Give an owner independent control over two local studio actions after a managed run completes. Playtest and art review queues start in simulation. The operator can observe requests, approve individually, authorize a specific workflow or allow bounded delivery.

## Changes

- [`packages/pipeline/src/pipeline/action_board.py:L1-L362`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/action_board.py#L1-L362) — Apply per-action modes, grants, expiry and budgets. Bind operator decisions to a specific project, action and accepted evidence. Reconstruct receipts and history without replaying deliveries.
- [`packages/pipeline/src/pipeline/workflow_approvals.py:L1-L256`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/workflow_approvals.py#L1-L256) — Expose the supervised operator CLI. Check current workflow policy, accepted submissions and stored artifact bytes. Recheck authority and expiry immediately before publishing a private inbox item.
- [`packages/pipeline/src/pipeline/operator_store.py:L1-L258`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/operator_store.py#L1-L258) — Share the existing private file checks, serialization, locking and atomic replacement routines. Let callers refuse publication after staging.
- [`packages/pipeline/src/pipeline/creative_memory.py:L16-L22`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/creative_memory.py#L16-L22), [`packages/pipeline/src/pipeline/creative_memory.py:L105-L128`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/creative_memory.py#L105-L128), [`packages/pipeline/src/pipeline/creative_memory.py:L175-L214`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/creative_memory.py#L175-L214) — Keep preference-specific validation and retention separate while using the shared storage checks.
- [`packages/pipeline/src/pipeline/action_checks.py:L1-L214`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/action_checks.py#L1-L214) — Exercise evidence changes, revocation, pause and restore, and the delivery budget with synthetic inputs.
- [`packages/pipeline/src/pipeline/export_ui.py:L227-L234`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/src/pipeline/export_ui.py#L227-L234) — Add four offline controls to default Evals only.
- [`packages/pipeline/tests/test_action_board.py:L1-L250`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_action_board.py#L1-L250) — Cover staged promotion, expiry, stale versions, quota preservation, confidential fields, and scoped decisions.
- [`packages/pipeline/tests/test_workflow_approvals.py:L1-L308`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_workflow_approvals.py#L1-L308) — Test the operator adapter against disposable completed runs, changed evidence, concurrent retries and revoked authority.
- [`packages/pipeline/tests/test_action_checks.py:L1-L87`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_action_checks.py#L1-L87) — Confirm dashboard scoping and verify that simulated delivery regressions fail the controls.
- [`packages/pipeline/tests/test_creative_memory.py:L10`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_creative_memory.py#L10), [`packages/pipeline/tests/test_creative_memory.py:L209-L232`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_creative_memory.py#L209-L232), [`packages/pipeline/tests/test_creative_memory.py:L250-L259`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/packages/pipeline/tests/test_creative_memory.py#L250-L259) — Point existing permission and failed-publication tests at the shared storage boundary.
- [`docs/plans/action-approvals.md:L1-L112`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/docs/plans/action-approvals.md#L1-L112) — Document the supported actions, explicit operator commands, rollback and deployment limits.
- [`docs/plans/organization-runtime.md:L71`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/docs/plans/organization-runtime.md#L71) — Relate the supervised pilot to the broader rollout checks.
- [`docs/roadmap.md:L21`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/docs/roadmap.md#L21) — Record P9 progress and the external delivery boundary.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/studio-approvals/CHANGELIST.md#L1) — List the reviewed files and local verification.

## Why

An owner may trust routine playtest scheduling while still wanting to approve every art review. Permission for one version of a build must never carry over to a changed artifact or survive a pause. Concurrent retries must use a single slot.

## Subsystem Impact

This is a supervised local pilot using the existing operator identity. The only effect is an entry in a private review inbox. It grants no worker rights and performs no external publication, paid action or automated review. Creative preferences and approvals use separate ledgers. No live rollout or data migration is required.

## Verification

- From `packages/pipeline`, `python -B -m pytest -p no:cacheprovider -q --tb=line tests/test_action_board.py tests/test_action_checks.py tests/test_workflow_approvals.py tests/test_workflow_access.py tests/test_creative_memory.py tests/test_creative_memory_windows.py tests/test_studio_memory.py tests/test_creative_memory_checks.py` passed all 80 tests on Windows.
- `python -B -m pipeline.action_checks` passed all four controls. Checked the default export for ten passing action, creative memory and recovery rows and no private fixture markers.
- Parsed all six PowerShell examples. A disposable operator CLI smoke test and three concurrent delivery calls produced one inbox item and consumed one slot. Verified that pausing and restoring playtests left art review in simulation.
