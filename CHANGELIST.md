## Summary

Closes #96. Require independent, authenticated evidence for supervised jobs. The synthetic dashboard export reports one verified job, one failed, four pending and one missing out of seven expected attempts.

## Changes

- [`packages/pipeline/src/pipeline/outcomes.py:L25-L353`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/pipeline/src/pipeline/outcomes.py#L25-L353) Authenticates intake, observations and owner decisions. Keeps trusted in-memory portability fixtures separate from receipt ingestion.
- [`packages/pipeline/src/pipeline/export_ui.py:L86-L587`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/pipeline/src/pipeline/export_ui.py#L86-L587) Accepts trusted writer keys through the Python API or an opt-in standard input stream.
- [`packages/harness/src/harness/verifier.py:L18-L115`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/harness/src/harness/verifier.py#L18-L115) Keeps the write log outside the worker handle, keeps lost acknowledgments unknown until a confirmed retry and rejects late writes.
- [`packages/harness/src/harness/runner.py:L64-L143`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/harness/src/harness/runner.py#L64-L143) Preserves the run ID and effect verdict alongside the overall evaluation result.
- [`packages/harness/tests/test_trial_evidence.py:L239-L317`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/harness/tests/test_trial_evidence.py#L239-L317) Tests spoofed writes, stale values, closed handles and independent JSONL verdicts.
- [`packages/pipeline/tests/test_outcomes.py:L14-L305`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/packages/pipeline/tests/test_outcomes.py#L14-L305) Checks writer separation, exact binding, duplicate receipts, legacy jobs and dashboard totals.
- [`docs/outcome-integrity.md:L1-L64`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/docs/outcome-integrity.md#L1-L64) Documents the supervised procedure, trust boundary and disposable example.
- [`docs/roadmap.md:L49`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/docs/roadmap.md#L49) Records milestone 1 evidence and the remaining isolation check.
- [`CHANGELIST.md:L1-L3`](https://github.com/Reality-Rode/core/blob/fix/independent-outcomes-96-h6/CHANGELIST.md#L1-L3) Summarizes this delivery and links the issue.

## Why

A worker's claim or an unsigned observation could previously look like independent confirmation. A stale value could also survive a dropped write. Each observation now requires a distinct assigned writer and matches the expected turn, input digest, operation and revision.

## Subsystem Impact

The harness checks an acknowledged write and readback. Pipeline reporting keeps policy, declaration, independent effect and approval separate. Legacy intake remains visible. Without trusted keys the exporter awards no authenticated credit. Operators must protect writer identities, keys, the recorder and the history against deletion or rollback.

## Verification

The first revision broke the in-memory portability checks by requiring writer keys for trusted synthetic fixtures. The corrected revision authenticates stored receipts before reconciliation. A caught store error now leaves the effect unknown until a confirmed retry. With checkout package sources on the Python path, the following checks passed against synthetic jobs and temporary stores.

- `python -B -m pytest -q --import-mode=importlib packages/harness/tests/test_trial_evidence.py packages/pipeline/tests/test_outcomes.py --tb=line --disable-warnings` passed 66 tests.
- `python -B -m pytest -q --import-mode=importlib packages/harness/tests packages/pipeline/tests/test_outcomes.py packages/pipeline/tests/test_dashboard_sources.py packages/pipeline/tests/test_export_ui.py packages/pipeline/tests/test_portability_checks.py packages/pipeline/tests/test_portability_export.py packages/pipeline/tests/test_independent_trials.py --tb=line --disable-warnings` passed 180 tests. Only the two independently labeled jobs entered the silent-failure sample. One declared success failed its effect check.
- `git diff --check` passed.
