# Changelist

## Summary

Add a reproducible screen for startup cost and adherence on top of #24. Evaluate the same real admission and scripted transition under three visible renderings. Keep production rendering unchanged.

## Changes

- [`evals/startup_suite/dev.json:L1-L192`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/evals/startup_suite/dev.json#L1-L192) Define four paired development scenarios with independent role, rule, path and state expectations.
- [`evals/startup_suite/confirmation.json:L1-L96`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/evals/startup_suite/confirmation.json#L1-L96) Keep review recovery and completion together in a separate four-case split.
- [`packages/pipeline/src/pipeline/startup_benchmark.py:L42-L379`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/packages/pipeline/src/pipeline/startup_benchmark.py#L42-L379) Replay auto-admission, handoffs, failed assertions, Git changes and rework in disposable repositories with a separate child environment. Report outcomes, cost and missing evidence.
- [`packages/pipeline/src/pipeline/startup_cost.py:L1-L139`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/packages/pipeline/src/pipeline/startup_cost.py#L1-L139) Project the visible pack without changing retrieval or audit fields, then fingerprint the full response and pack separately for local counting.
- [`packages/pipeline/src/pipeline/export_ui.py:L82-L88`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/packages/pipeline/src/pipeline/export_ui.py#L82-L88) Add an opt-in default-organization startup screen to Evals. Exclude the cases from production metrics and the agent inventory.
- [`packages/pipeline/tests/test_startup_benchmark.py:L1-L193`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/packages/pipeline/tests/test_startup_benchmark.py#L1-L193) Prove a missing sentence fails even with its ID intact. Check reintroduced handoff instructions, malformed receipts, state transitions, Git isolation, incomplete counts and export failures.
- [`packages/pipeline/tests/test_startup_cost.py:L1-L133`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/packages/pipeline/tests/test_startup_cost.py#L1-L133) Verify note boundaries, nested examples, retained audit fields, captured CLI text and digest-bound measurements.
- [`docs/plans/startup-benchmark-plan.md:L46-L102`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/docs/plans/startup-benchmark-plan.md#L46-L102) Provide commands for local replay, independent token counting and reproducible comparisons.
- [`docs/roadmap.md:L33-L35`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/docs/roadmap.md#L33-L35) Record the completed offline screen and the remaining need for model trials.
- [`CHANGELIST.md:L1-L7`](https://github.com/Reality-Rode/core/blob/feat/startup-benchmark/CHANGELIST.md#L1-L7) Document this stacked pull request and verification results.

## Why

An injected policy ID can survive the loss of the rule itself. A cheaper startup is worth testing only when the right role, obligations, assignment and workflow state survive.

## Subsystem Impact

All probes use synthetic data, temporary Git repositories and dry-run hooks. Only an explicit local capture prints full startup text. The optional reference counter is separate from the project environment. No model calls, billing estimates or changes to routing policy are involved.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_startup_benchmark.py packages/pipeline/tests/test_startup_cost.py` passed 36 checks. A rerun with the five Windows Git tests affected by the initial environment change passed 41/41. The previous development suite passed 48/48 and the harness, metrics and pipeline gates passed.
- `python -B -m pipeline.startup_benchmark` passed 8 cases per rendering. The four separate confirmation states passed as well. Two token-counted development reports matched byte for byte.
- The reference mean fell from 1,151 to 798 tokens without front matter and to 733 without either appendix or front matter. All three preserved the 30 checked rule excerpts. Actual model behavior and billed inputs remain unmeasured.
- `python -B -m pipeline.export_ui --org default --repo . --out results/export-check --startup` exported 24 development results outside the agent inventory.
