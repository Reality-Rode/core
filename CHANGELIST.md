## Summary

Phase 2 of 5. Show first-review returns, high-impact returns, repeat work, coverage and unlinked history in Overview. This builds on https://github.com/Reality-Rode/core/pull/50.

## Changes

- [`dashboard/scripts/review-metrics.test.mjs:L1`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/dashboard/scripts/review-metrics.test.mjs#L1) Check the displayed rates for empty and measured samples.
- [`dashboard/src/components/ReviewSummary.tsx:L1`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/dashboard/src/components/ReviewSummary.tsx#L1) Show request periods, coverage, severity and repeat work by review step.
- [`dashboard/src/lib/api.ts:L55`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/dashboard/src/lib/api.ts#L55) Type the additional optional export fields so older snapshots still load.
- [`dashboard/src/lib/reviewMetrics.ts:L1`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/dashboard/src/lib/reviewMetrics.ts#L1) Format measured fractions and empty denominators distinctly.
- [`dashboard/src/pages/Overview.tsx:L6`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/dashboard/src/pages/Overview.tsx#L6) Connect review reporting to the selected organization’s Overview.
- [`docs/metrics.md:L26`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/docs/metrics.md#L26) Define request cohorts, denominator rules and pilot checks.
- [`packages/pipeline/src/pipeline/export_ui.py:L196`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/packages/pipeline/src/pipeline/export_ui.py#L196) Include scoped aggregates and actual check outcomes in the dashboard export.
- [`packages/pipeline/src/pipeline/review_metrics.py:L1`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/packages/pipeline/src/pipeline/review_metrics.py#L1) Compute gate-specific rates and coverage from scoped first and subsequent requests.
- [`packages/pipeline/tests/test_review_metrics.py:L1`](https://github.com/Reality-Rode/core/blob/447443a9f64c732603902cc007b0f7c51c197518/packages/pipeline/tests/test_review_metrics.py#L1) Verify the ten-item cohort, incomplete reviews, redaction and history.

## Why

Counting retries as first attempts can hide a quality problem. These metrics preserve the original request cohort and show unknown ratings separately.

## Subsystem Impact

Adds selected-checkout aggregates to metrics and history. No reviewer text or submission identifiers are exported.

## Verification

`python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_dashboard_v2_export.py packages/pipeline/tests/test_export_ui_redaction.py` passed 18 tests. The updated unlinked-history check passed in the combined rerun. From dashboard on Node 24, `node --experimental-strip-types --test scripts/review-metrics.test.mjs`, `node node_modules/typescript/bin/tsc --noEmit` and `node node_modules/vite/bin/vite.js build` passed.
