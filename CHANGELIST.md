# Changelist

## Summary

Make the first roadmap milestone reproducible. Each trial needs fresh write evidence. The dashboard accounts for expected jobs, including those that never ran, and shows policy, declarations, independent results and approval separately.

## Changes

- [`packages/harness/src/harness/runner.py:L36-L110`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/harness/src/harness/runner.py#L36-L110) Check each attempt independently and report the effect even when schema or judge checks fail.
- [`packages/harness/src/harness/verifier.py:L18-L116`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/harness/src/harness/verifier.py#L18-L116) Track writes by attempt, including joined worker threads. Confirm values against memory or disk and distinguish booleans from numbers.
- [`packages/harness/tests/test_trial_evidence.py:L1-L86`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/harness/tests/test_trial_evidence.py#L1-L86) Exercise stale and repeated writes, missing keys, mutation, nulls, concurrent writes and file readback.
- [`packages/pipeline/src/pipeline/outcomes.py:L1-L195`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/pipeline/src/pipeline/outcomes.py#L1-L195) Match intake, worker turns, observations and owner decisions. Compute coverage, silent failures and paired correlation.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L514-L583`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/pipeline/src/pipeline/dashboard_export.py#L514-L583) Name recorded passes accurately, keep the legacy alias and detect constant scores before averaging.
- [`packages/pipeline/src/pipeline/export_ui.py:L150-L190`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/pipeline/src/pipeline/export_ui.py#L150-L190) Publish scoped job summaries and real control results. Keep synthetic controls out of the agent inventory and source records out of public feeds.
- [`packages/pipeline/tests/test_outcomes.py:L1-L132`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/packages/pipeline/tests/test_outcomes.py#L1-L132) Cover exact binding, missing runs, ambiguity, isolation, constant scores, independent denominators and a real admission through export.
- [`dashboard/src/lib/api.ts:L19-L60`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/dashboard/src/lib/api.ts#L19-L60) Type the new report while keeping older snapshots readable.
- [`dashboard/src/pages/Overview.tsx:L52-L290`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/dashboard/src/pages/Overview.tsx#L52-L290) Show evidence, sample counts and owner decisions separately from legacy pass history.
- [`dashboard/src/pages/Agents.tsx:L133`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/dashboard/src/pages/Agents.tsx#L133) Label pass rates without implying independent verification.
- [`docs/metrics.md:L3-L59`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/docs/metrics.md#L3-L59) Document how to reproduce the controls, supply independent labels and interpret each denominator.
- [`docs/ui-spec.md:L27`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/docs/ui-spec.md#L27) Describe Overview and Evals behavior.
- [`docs/plans/organization-runtime.md:L9-L11`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/docs/plans/organization-runtime.md#L9-L11) Separate supervised evidence from the planned enforcement boundary.
- [`docs/roadmap.md:L30`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/docs/roadmap.md#L30) Record progress and identify the next isolation checks.
- [`CHANGELIST.md:L1-L7`](https://github.com/Reality-Rode/core/blob/feat/outcome-verification/CHANGELIST.md#L1-L7) Capture the delivery scope and verification record.

## Why

A repeated trial could report success by reading a prior trial's write. A compliant turn with an unknown result also appeared as verified. Both problems inflated confidence and hid missing work.

## Subsystem Impact

The harness checks in-memory and file-backed effects. Pipeline export reads operator-controlled snapshots for the selected organization and checkout. Overview and Evals surface the results. Legacy histories remain readable. This change does not grant execution permissions or authenticate evidence writers.

## Verification

- From each package directory, `python -B -m pytest -q --tb=line -p no:cacheprovider` passed all six suites before review. The focused checks below include the subsequent review fixes.
- `python -B -m pytest -q --import-mode=importlib packages/harness/tests/test_trial_evidence.py packages/pipeline/tests/test_outcomes.py` passed 39 focused checks.
- `python -B -m harness.ci_gate` passed with pass^3 of 1.00. `python -B -m metrics.ci_gate` passed the fixture baselines.
- `python -B -m pipeline.ci_gate` passed the policy and injection gates. Tier 2 scored 25/26, Tier 3 scored 20/20 and holdout scored 18/19.
- `python -B -m pipeline.export_ui --org default --repo . --out results/outcome-check` produced four passing integrity controls and no invented production labels.
- In `dashboard`, `npm ci --include=optional --no-audit --no-fund --prefer-offline` and `npm run build` passed on Node 22.20.0. Chromium checks covered 1360 px and 390 px, expanded job detail, empty intake, legacy snapshots and the Evals filter.
