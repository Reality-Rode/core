## Summary

Phase 5 of 5. Compare one instruction revision against its baseline on paired, independently reviewed behavioral cases. Include verified upstream handoffs in workflow trials. This builds on https://github.com/Reality-Rode/core/pull/53.

## Changes

- [`dashboard/src/lib/api.ts:L313`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/dashboard/src/lib/api.ts#L313) Type the additional optional export fields so older snapshots still load.
- [`dashboard/src/pages/Experiments.tsx:L116`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/dashboard/src/pages/Experiments.tsx#L116) Display paired outcomes, high misses, retries, revisions and resource use.
- [`docs/experiment-loop.md:L3`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/docs/experiment-loop.md#L3) Document isolated behavioral campaigns and interpretation limits.
- [`packages/pipeline/src/pipeline/experiment_loop.py:L662`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/packages/pipeline/src/pipeline/experiment_loop.py#L662) Keep confirmation and holdout budgeting in the promotion controller.
- [`packages/pipeline/src/pipeline/experiment_runner.py:L417`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/packages/pipeline/src/pipeline/experiment_runner.py#L417) Expose development comparisons without access to confirmation cases.
- [`packages/pipeline/src/pipeline/export_ui.py:L645`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/packages/pipeline/src/pipeline/export_ui.py#L645) Include scoped aggregates and actual check outcomes in the dashboard export.
- [`packages/pipeline/src/pipeline/review_experiments.py:L1`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/packages/pipeline/src/pipeline/review_experiments.py#L1) Bind paired trials to exact instructions, checkers, cases and decision criteria.
- [`packages/pipeline/tests/test_review_experiments.py:L1`](https://github.com/Reality-Rode/core/blob/9c113f6c81f6735f95756ce8e13b8a39af8a554f/packages/pipeline/tests/test_review_experiments.py#L1) Exercise strict comparison guards, budget limits and safe public projections.

## Why

A lower return rate could reflect weaker review. Compare first attempts, critical misses, false returns on clean work and eventual approval under the same checker.

## Subsystem Impact

Adds opt-in development and confirmation commands plus private experiment records and a dashboard summary. Trials run against isolated legacy packs. The synthetic holdout is visible to repository readers. Confirmation does not publish or apply instructions.

## Verification

`python -B -m pytest -q --tb=short packages/pipeline/tests/test_review_experiments.py packages/pipeline/tests/test_experiment_runner.py packages/pipeline/tests/test_experiment_loop.py packages/pipeline/tests/test_experiment_registry.py` passed 28 tests. The paired runner used synthetic provider responses. From dashboard on Node 24, `node node_modules/typescript/bin/tsc --noEmit` and `node node_modules/vite/bin/vite.js build` passed.
