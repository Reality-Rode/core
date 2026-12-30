## Summary

Refs #89. Prepare a reproducible count of the first 20 consecutive real code reviews. Collection remains open for independent verification.

## Changes

- [`scripts/review_pilot.py:L1-L154`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/scripts/review_pilot.py#L1-L154) Match private assignments to exact receipts and report aggregate gaps and registered coverage.
- [`scripts/test_review_pilot.py:L1-L152`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/scripts/test_review_pilot.py#L1-L152) Exercise mixed decisions, retries, omissions and the 20-assignment boundary in disposable data.
- [`docs/review-baseline.md:L1-L59`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/review-baseline.md#L1-L59) Explain collection, independent verification, interpretation and replay selection.
- [`docs/metrics.md:L70`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/metrics.md#L70) Link the fixed sample to the dashboard definitions.
- [`docs/review-ledger.md:L9`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/review-ledger.md#L9) Keep registration failures visible before dispatch.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/roadmap.md#L14) Record the disposable evidence and remaining live check.
- [`CHANGELIST.md:L1-L26`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/CHANGELIST.md#L1-L26) Record scope and verification for this PR.

## Why

A dashboard built from registered requests cannot reveal assignments that never reached the ledger. An independent log preserves their place even if later reviews succeed.

## Subsystem Impact

A local read-only script uses the existing organization resolver, ledger and review metrics. Dashboard behavior, registration and storage stay unchanged. The script relies on trusted private logs and readable stores. The baseline still needs a full sample, independent reconciliation and a decision on a recurring finding.

## Verification

- `python -B -m pytest -q scripts/test_review_pilot.py packages/pipeline/tests/test_review_capture.py packages/pipeline/tests/test_org_isolation.py packages/pipeline/tests/test_dispatch_boundaries.py --tb=line` passed 49 tests, including a regression for equivalent timestamps with different offsets. The mixed synthetic case gave coverage of 4/6 and first returns of 2/3. No pilot rates are inferred from these tests.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
