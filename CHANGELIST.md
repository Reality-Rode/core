## Summary

Phase 4 of 5. Quarantine confirmed findings, approve compact development cases, and show replay outcomes and coverage in Evals and Overview. This builds on https://github.com/Reality-Rode/core/pull/52.

## Changes

- [`dashboard/scripts/check-lists.test.mjs:L15`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/dashboard/scripts/check-lists.test.mjs#L15) Verify separate replay sources and grouping.
- [`dashboard/src/lib/api.ts:L70`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/dashboard/src/lib/api.ts#L70) Type the additional optional export fields so older snapshots still load.
- [`dashboard/src/lib/checkLists.ts:L4`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/dashboard/src/lib/checkLists.ts#L4) Group review cases independently of other checks and each other.
- [`dashboard/src/pages/Overview.tsx:L158`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/dashboard/src/pages/Overview.tsx#L158) Connect review reporting to the selected organization’s Overview.
- [`docs/review-cases.md:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/docs/review-cases.md#L1) Document approval, replay and manual examples.
- [`evals/review_suite/dev.json:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/evals/review_suite/dev.json#L1) Exercise duplicate writes, useful corrections and reviewer calibration.
- [`evals/review_suite/holdout.json:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/evals/review_suite/holdout.json#L1) Reserve separate synthetic families for the promotion controller.
- [`evals/review_suite/verify_dev_output.py:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/evals/review_suite/verify_dev_output.py#L1) Validate bounded JSON answers without executing worker output.
- [`packages/pipeline/src/pipeline/closedloop_harvest.py:L10`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/src/pipeline/closedloop_harvest.py#L10) Add private review harvesting and avoid duplicate legacy candidates.
- [`packages/pipeline/src/pipeline/dashboard_records.py:L27`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/src/pipeline/dashboard_records.py#L27) Use fixed public titles for replay records.
- [`packages/pipeline/src/pipeline/export_ui.py:L201`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/src/pipeline/export_ui.py#L201) Include scoped aggregates and actual check outcomes in the dashboard export.
- [`packages/pipeline/src/pipeline/review_cases.py:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/src/pipeline/review_cases.py#L1) Quarantine confirmed occurrences and require explicit development approval.
- [`packages/pipeline/src/pipeline/review_replay.py:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/src/pipeline/review_replay.py#L1) Grade approved outputs with fixed checkers and save fingerprinted results.
- [`packages/pipeline/tests/test_dashboard_sources.py:L128`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/tests/test_dashboard_sources.py#L128) Check that practice results stay separate from live denominators.
- [`packages/pipeline/tests/test_review_cases.py:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/tests/test_review_cases.py#L1) Verify scope, occurrence deduplication, approvals and deferral.
- [`packages/pipeline/tests/test_review_replay.py:L1`](https://github.com/Reality-Rode/core/blob/030722dd46665ebfceedbe82bf77f45ccd4f0575/packages/pipeline/tests/test_review_replay.py#L1) Verify broken and corrected cases, stale evidence and safe result fields.

## Why

A correct role assignment can still produce a broken component. An independent behavior check can catch this while a smaller example can exercise an expensive scenario.

## Subsystem Impact

The new path uses local SQLite, synthetic fixtures and fixed JSON checkers. Existing routing candidates remain available. The reserved synthetic examples are visible to repository readers and require independent calibration before a real study.

## Verification

`python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_session_hook_rework.py packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_workflow_review_events.py packages/pipeline/tests/test_review_cases.py packages/pipeline/tests/test_review_replay.py packages/pipeline/tests/test_dashboard_sources.py` passed 35 tests in the integration checkout. The dashboard build passed on Node 24. The independent review confirmed that separate replay cases no longer collapse into one attempt group.
