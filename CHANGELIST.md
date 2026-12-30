## Summary

Refs #89. Document the private reconciliation and why the evidence does not yet qualify for #95. Live counts remain private pending owner approval.

## Changes

- [`docs/review-baseline.md:L3-L11`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/review-baseline.md#L3-L11) Explain the fixed-window comparison, the replay decision and the proposed next experiment.
- [`docs/review-baseline.md:L67`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/review-baseline.md#L67) State the evidence required before selecting a case.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/docs/roadmap.md#L14) Update queue row 3 with the result and the outstanding approval.
- [`CHANGELIST.md:L1-L23`](https://github.com/Reality-Rode/core/blob/pilot/review-baseline-89-g5/CHANGELIST.md#L1-L23) Record this PR’s scope and checks.

## Why

An all-time dashboard includes requests outside a fixed sample. Repeated returns on one item also cannot establish that the same failure recurred on a comparable fixture.

## Subsystem Impact

Documentation only. The ledger, dashboard calculations and instructions remain unchanged. No trial started.

## Verification

- `python -B -m pytest -q scripts/test_review_pilot.py packages/pipeline/tests/test_review_capture.py packages/pipeline/tests/test_org_isolation.py packages/pipeline/tests/test_dispatch_boundaries.py --tb=line` passed all 49 tests.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed. The private reconstruction agreed with the same-window dashboard calculation.
