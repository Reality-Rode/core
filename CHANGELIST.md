# Changelist

## Summary

An operator can inspect an interrupted managed workflow before continuing. Retries after proven non-delivery keep the same operation ID, and a read-only recovery report identifies the next worker or unresolved effect.

## Changes

- [`packages/pipeline/src/pipeline/workflow_recovery.py:L1-L167`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_recovery.py#L1-L167) — Read a consistent SQLite snapshot and show which effects need reconciliation before any retry.
- [`packages/pipeline/src/pipeline/session_hook.py:L2158-L2200`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/session_hook.py#L2158-L2200), [`packages/pipeline/src/pipeline/session_hook.py:L2316-L2321`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/session_hook.py#L2316-L2321) — Expose operator-only recovery and expiry commands.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L555-L590`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_controller.py#L555-L590), [`packages/pipeline/src/pipeline/workflow_controller.py:L982-L985`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_controller.py#L982-L985), [`packages/pipeline/src/pipeline/workflow_controller.py:L1063-L1072`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_controller.py#L1063-L1072) — Authorize expiry pauses and pass the operation ID to offline dispatch callers and trusted completion hooks.
- [`packages/pipeline/src/pipeline/workflow_engine.py:L336-L387`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_engine.py#L336-L387), [`packages/pipeline/src/pipeline/workflow_engine.py:L1009-L1155`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_engine.py#L1009-L1155) — Validate legacy replacement chains and preserve the logical identity of a delivery across attempts.
- [`packages/pipeline/src/pipeline/workflow_recovery_checks.py:L1-L362`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/workflow_recovery_checks.py#L1-L362) — Reopen synthetic runs after interruption and check transport, hook and rework behavior.
- [`packages/pipeline/src/pipeline/export_ui.py:L226-L231`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/src/pipeline/export_ui.py#L226-L231) — Add the four checks to default dashboard Evals.
- [`packages/pipeline/tests/test_workflow_operations.py:L1-L255`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/tests/test_workflow_operations.py#L1-L255) — Exercise replacement IDs, legacy data, stale deliveries and replay of an unresolved operator decision.
- [`packages/pipeline/tests/test_workflow_recovery.py:L1-L227`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/tests/test_workflow_recovery.py#L1-L227) — Check authorization, scope, expiry and next actions.
- [`packages/pipeline/tests/test_workflow_recovery_checks.py:L1-L76`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/packages/pipeline/tests/test_workflow_recovery_checks.py#L1-L76) — Exercise the dashboard integration and verify that unsafe retry advice fails the controls.
- [`docs/plans/workflow-v2.md:L85-L121`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/docs/plans/workflow-v2.md#L85-L121) — Document operator commands, reconciliation and receiver obligations.
- [`docs/plans/organization-runtime.md:L47`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/docs/plans/organization-runtime.md#L47) — Link recovery to the job lifecycle.
- [`docs/roadmap.md:L19`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/docs/roadmap.md#L19) — Track P7 and its outstanding live verification.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/workflow-recovery/CHANGELIST.md#L1) — Record scope and verification for this pull request.

## Why

A worker can stop after a receiver accepts an action but before the local receipt is saved. Checking the receiver first prevents a blind retry. After a rejection the original owner needs the exact finding and the unaffected submissions must survive.

## Subsystem Impact

Applies to supervised managed workflows. The existing rollout and operator checks still apply. No schema migration or change to the live Codex provider protocol. External receivers must support deduplication and verification for safe retries.

## Verification

- `python -B -m pipeline.workflow_recovery_checks` passed all four isolated controls.
- From `packages/pipeline`, `python -B -m pytest -q tests/test_workflow_recovery.py tests/test_workflow_operations.py tests/test_workflow_recovery_checks.py tests/test_workflow_engine.py tests/test_workflow_controller.py tests/test_workflow_access.py` passed 55 tests.
- Verified the default dashboard export includes four passing recovery rows.
