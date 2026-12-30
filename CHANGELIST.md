## Summary

Closes #88. The coordinator can now trace a code review from assignment to the selected organization’s dashboard. A managed request with evidence of a completed gate or return stays visible as missing if its decision event is lost and only eligible reviewers could have decided it.

## Changes

- [`packages/pipeline/src/pipeline/workflow_review_events.py:L139-L221`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/packages/pipeline/src/pipeline/workflow_review_events.py#L139-L221) Check completed gates and rejection history for lost decisions while excluding partial work and recorded mock returns.
- [`packages/pipeline/tests/test_review_capture.py:L1-L217`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/packages/pipeline/tests/test_review_capture.py#L1-L217) Reconcile synthetic legacy and managed requests through the dashboard and simulate lost events.
- [`docs/review-ledger.md:L9-L68`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/docs/review-ledger.md#L9-L68) Explain when to register an assignment and how to verify its receipt.
- [`docs/managed-reviews.md:L7-L9`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/docs/managed-reviews.md#L7-L9) Identify eligible managed inputs and distinguish missing decisions from missing assignments.
- [`docs/metrics.md:L42-L66`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/docs/metrics.md#L42-L66) Provide the first-request check and expected counts.
- [`docs/roadmap.md:L13`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/docs/roadmap.md#L13) Add the capture result and the next check before the pilot.
- [`CHANGELIST.md:L1-L28`](https://github.com/Reality-Rode/core/blob/fix/p0-reviews-30f2/CHANGELIST.md#L1-L28) Record the diagnosis and verification for this PR.

## Why

A passing legacy turn can leave the report empty. The coordinator must register the assignment and the reviewer must link the decision to the exact submission. In a disposable managed store, removing the acceptance event left a request open. Removing the return event made a rewind look like a cancellation and reduced the coverage denominator.

## Subsystem Impact

The managed reader preserves coverage without manufacturing a verdict or changing stored history. The dashboard and history keep their existing aggregate format. Missing assignments still require a private assignment log. Automatic registration remains in #90 and the real 20-request pilot remains in #89.

## Verification

- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_capture.py packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_workflow_review_events.py packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_session_hook_rework.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_dashboard_v2_export.py packages/pipeline/tests/test_export_ui_redaction.py` passed all 54 tests.
- Eight synthetic code-review IDs matched. Five of seven noncanceled requests had decisions. Two of three first reviews returned, one high and one unrated. Both corrections passed. The dashboard export and history matched the private summary.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_capture.py -k partial_work` passed all eight shared-worker cases covering incomplete work, rewinds and lost events from live and mock reviewers.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
