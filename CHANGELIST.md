## Summary

Phase 3 of 5. Read test, review and security decisions from the managed workflow snapshot and retain severity separately from routing evidence. This builds on https://github.com/Reality-Rode/core/pull/51.

## Changes

- [`docs/managed-reviews.md:L1`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/docs/managed-reviews.md#L1) Explain review attribution, evidence boundaries and live drill handling.
- [`packages/pipeline/src/pipeline/review_metrics.py:L15`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/src/pipeline/review_metrics.py#L15) Combine the managed and legacy projections for the selected organization.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L52`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/src/pipeline/workflow_controller.py#L52) Accept structured impact annotations while preserving trusted gate validation.
- [`packages/pipeline/src/pipeline/workflow_engine.py:L15`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/src/pipeline/workflow_engine.py#L15) Validate finding metadata and keep it separate from repair and public receipts.
- [`packages/pipeline/src/pipeline/workflow_review_events.py:L1`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/src/pipeline/workflow_review_events.py#L1) Read committed gate decisions from one read-only snapshot and exclude mock inputs.
- [`packages/pipeline/tests/test_workflow_controller.py:L68`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/tests/test_workflow_controller.py#L68) Exercise annotations on the live submission and rejection paths.
- [`packages/pipeline/tests/test_workflow_review_events.py:L1`](https://github.com/Reality-Rode/core/blob/6d440e249b5d98d4abf89b7fa3cb99cab63cc633/packages/pipeline/tests/test_workflow_review_events.py#L1) Cover exact predecessors, repeated dispatch, older packets and organization isolation.

## Why

The gate reviewer and returned predecessor can both appear rejected in a trace. The committed decision is the unit that should be counted.

## Subsystem Impact

Extends the managed controller, engine and read-only reporting. The legacy ledger and existing independent gate checks remain available.

## Verification

`python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_session_hook_rework.py packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_workflow_review_events.py packages/pipeline/tests/test_review_cases.py packages/pipeline/tests/test_review_replay.py packages/pipeline/tests/test_dashboard_sources.py` passed 35 tests in the integration worktree, including the downstream replay feature. The workflow team also passed 34 checks across the managed projection, controller, engine, trace and trusted check suites. Managed evidence was tested in isolated stores.
