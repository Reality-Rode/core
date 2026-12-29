## Summary

Phase 1 of 5. Open explicit review requests, bind decisions to the assigned reviewer and submitted digest, and preserve impact separately from the decision to return work.

## Changes

- [`docs/review-ledger.md:L1`](https://github.com/Reality-Rode/core/blob/0efe34e5fd17e53317bc39eb18f1e1df85b5c92c/docs/review-ledger.md#L1) Document the reviewer and coordinator commands, trust boundary and pilot.
- [`packages/pipeline/src/pipeline/review_events.py:L1`](https://github.com/Reality-Rode/core/blob/0efe34e5fd17e53317bc39eb18f1e1df85b5c92c/packages/pipeline/src/pipeline/review_events.py#L1) Store scoped review requests, finding impact and immutable decision receipts in SQLite.
- [`packages/pipeline/src/pipeline/session_hook.py:L14`](https://github.com/Reality-Rode/core/blob/0efe34e5fd17e53317bc39eb18f1e1df85b5c92c/packages/pipeline/src/pipeline/session_hook.py#L14) Bind CLI decisions and retried rework to the assigned reviewer and exact submission.
- [`packages/pipeline/tests/test_review_events.py:L1`](https://github.com/Reality-Rode/core/blob/0efe34e5fd17e53317bc39eb18f1e1df85b5c92c/packages/pipeline/tests/test_review_events.py#L1) Exercise binding, classification, isolation, cancellation and conflict handling.
- [`packages/pipeline/tests/test_session_hook_rework.py:L159`](https://github.com/Reality-Rode/core/blob/0efe34e5fd17e53317bc39eb18f1e1df85b5c92c/packages/pipeline/tests/test_session_hook_rework.py#L159) Verify legacy compatibility, linked rework and interrupted receipt recovery.

## Why

A reviewer can complete the review successfully while returning the work. Counting failed sessions cannot measure the frequency or severity of those returns.

## Subsystem Impact

Adds an opt-in organization-local ledger to the legacy session hook. Existing clients keep their current behavior. Local operators remain responsible for verifying the submitted bytes.

## Verification

From the checkout with package sources on PYTHONPATH, `python -B -m pytest -q -p no:cacheprovider packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_session_hook_rework.py` passed all 18 tests. These include interrupted state and turn writes, conflict resolution, scope, advisory findings and resubmission.
