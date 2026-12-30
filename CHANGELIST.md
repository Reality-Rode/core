## Summary

Closes #90. A handoff to a separate reviewer now registers the exact submission before returning instructions. A retry reuses the same request. The dashboard keeps missing evidence visible and counts an exact managed assignment once.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1948-L1966`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/packages/pipeline/src/pipeline/session_hook.py#L1948-L1966) Lock both sessions, check role and workflow scope and withhold dispatch instructions on failure or closure.
- [`packages/pipeline/src/pipeline/review_events.py:L152-L240`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/packages/pipeline/src/pipeline/review_events.py#L152-L240) Derive the gate and request ID, validate exact retries and link corrections in the ledger transaction.
- [`packages/pipeline/src/pipeline/workflow_review_events.py:L132-L191`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/packages/pipeline/src/pipeline/workflow_review_events.py#L132-L191) Keep managed rounds in assignment order. Preserve a verified peer verdict and explicit cancellation when dispatch evidence is incomplete.
- [`packages/pipeline/src/pipeline/review_metrics.py:L12-L32`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/packages/pipeline/src/pipeline/review_metrics.py#L12-L32) Prefer managed evidence only for a historical duplicate with the same work item and exact scoped revision.
- [`packages/pipeline/tests/test_review_registration.py:L1-L260`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/packages/pipeline/tests/test_review_registration.py#L1-L260) Exercise both workflows and prove a distinct work item with identical bytes and submission ID retains its own verdict.
- [`docs/managed-reviews.md:L1-L41`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/docs/managed-reviews.md#L1-L41) Explain the handoff, retries, work-item-aware reconciliation and evidence gaps.
- [`docs/roadmap.md:L13`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/docs/roadmap.md#L13) Track the remaining supervised reconciliation.
- [`CHANGELIST.md:L1-L29`](https://github.com/Reality-Rode/core/blob/feat/review-registration-90-g5/CHANGELIST.md#L1-L29) Record this delivery and the checks below.

## Why

The legacy workflow could finish a clean review without a request. Capturing the assignment before dispatch keeps an unanswered request visible and gives the reviewer a stable ID for the verdict.

## Subsystem Impact

The legacy session hook accepts a separate reviewer and exact submission metadata. Ordinary role changes and old manual clients remain supported. The managed controller retains sole authority over its dispatches and decisions. No historical verdicts are added. The 20-request pilot remains separate.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_review_registration.py packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_review_capture.py packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_workflow_review_events.py --tb=short` passed all 33 checks. Five synthetic legacy assignments yielded two decisions, one cancellation, one conflict and one open request. Both dashboard exports showed two decisions out of four eligible requests. Three additional regression cases first reproduced lost peer verdicts and cancellation, then passed after the fix.
- The focused suite also verifies that a distinct legacy work item with the same submission ID and digest keeps its own return while the exact same-work-item historical mirror is counted only as managed evidence.
- `python -B -m pytest -q packages/pipeline/tests/test_review_registration.py -k concurrent --tb=short` passed all three gates after correcting a Windows race during first use.
- `git diff --check` passed.
- `python -B -m pytest -q packages --tb=line` encountered two modules named test_store during collection. Separate package runs with `python -B -m pytest -q packages/<package>/tests --tb=line` avoid the collision. See the issue handoff for results.
