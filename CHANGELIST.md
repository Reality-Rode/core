## Summary

Refs #92. Keep the current startup renderer. Removing front matter and the omitted-note appendix cut mean reference input by 30.4% in eight scripted development cases. Model behavior remains unmeasured.

## Changes

- [`packages/pipeline/src/pipeline/startup_trials.py:L1-L342`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/packages/pipeline/src/pipeline/startup_trials.py#L1-L342) freezes the comparison and exact tool contract, records mock-tool observations and scores paired results without dispatching any model calls.
- [`packages/pipeline/tests/test_startup_trials.py:L1-L219`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/packages/pipeline/tests/test_startup_trials.py#L1-L219) checks synthetic 16- and 72-attempt schedules, incomplete evidence, forbidden actions, repeat failures and cost decisions.
- [`docs/plans/startup-benchmark-plan.md:L104-L147`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/docs/plans/startup-benchmark-plan.md#L104-L147) records the offline measurements, reproduction commands, private evidence contract and approval gates.
- [`docs/roadmap.md:L16`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/docs/roadmap.md#L16) and [`docs/roadmap.md:L51`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/docs/roadmap.md#L51) track the pending behavioral comparison.
- [`CHANGELIST.md:L1-L28`](https://github.com/Reality-Rode/core/blob/feat/startup-trials-92-h6/CHANGELIST.md#L1-L28) records scope, checks and outstanding work for this PR.

## Why

A scripted hook replay can preserve mandatory text while a worker still takes a wrong action. The scorer checks the entire call sequence, report, final files and workflow state. It keeps missing evidence visible and rejects confirmation without a qualifying screen and private case commitments.

## Subsystem Impact

Offline pipeline evaluation only. No new dependencies, live experiments, rendering changes or public traces. A trusted host must record actual calls and usage. Independent unseen cases, an approved snapshot and a budget for 16 screening attempts remain outstanding. Only a qualifying finalist can proceed to 72 separately approved confirmation attempts.

## Verification

From the repository root with local package sources on `PYTHONPATH` and the plan’s pinned offline count receipt, the following checks passed.

- `python -B -m pipeline.injection_benchmark --split dev --json` passed 48/48. `python -B -m pipeline.startup_benchmark --counts $receipt` passed 8/8 for each rendering with 30/30 mandatory excerpts. Mean reference tokens fell from 1,308.625 to 911.125 and maximum from 1,723 to 1,073.
- `python -B -m pipeline.startup_trials --model offline-fixture-v1 --effort medium --counts $receipt` returned `retain_baseline` with 16 missing observations.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_startup_benchmark.py packages/pipeline/tests/test_startup_cost.py packages/pipeline/tests/test_startup_trials.py` passed 66 tests.
- `python -B -m pipeline.export_ui --org default --repo . --startup --out $privateOutput` exported 24 passing scripted rows. `git diff --check` passed.
