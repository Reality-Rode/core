# Changelist

## Summary

Save a director-approved creative decision for a single project. An authorized operator can recall both alternatives and their context, replace a decision using new evidence, or withdraw it.

## Changes

- [`packages/pipeline/src/pipeline/creative_memory.py:L1-L496`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/src/pipeline/creative_memory.py#L1-L496) — Scope the private ledger to the checkout, named organization and project. Check operator access, expiry, duplicate pairs and current version.
- [`packages/pipeline/src/pipeline/studio_memory.py:L1-L130`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/src/pipeline/studio_memory.py#L1-L130) — Import only matched development reviews. Reject benchmark holdouts, require confirmation and label recalled examples as untrusted data.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L1-L198`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/src/pipeline/creative_memory_checks.py#L1-L198) — Exercise isolation and withdrawal using disposable synthetic inputs.
- [`packages/pipeline/src/pipeline/export_ui.py:L228-L233`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/src/pipeline/export_ui.py#L228-L233) — Include synthetic outcomes in default dashboard Evals.
- [`packages/pipeline/tests/test_creative_memory.py:L1-L312`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/tests/test_creative_memory.py#L1-L312) — Cover retention, withdrawal, access changes, scope, persistence and competing edits.
- [`packages/pipeline/tests/test_studio_memory.py:L1-L253`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/tests/test_studio_memory.py#L1-L253) — Check private packet validation, redacted errors and the approved example lifecycle.
- [`packages/pipeline/tests/test_creative_memory_checks.py:L1-L111`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/tests/test_creative_memory_checks.py#L1-L111) — Check the offline controls and the data visible in Evals.
- [`docs/plans/game-dev-studio.md:L63-L110`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/docs/plans/game-dev-studio.md#L63-L110) — Document the approval process, inputs and operator commands.
- [`docs/roadmap.md:L20`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/docs/roadmap.md#L20) — State what remains before any automated use.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/CHANGELIST.md#L1) — Record scope and verification for review.
- [`packages/pipeline/src/pipeline/creative_memory_windows.py:L1-L166`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/src/pipeline/creative_memory_windows.py#L1-L166) — Reject permissive Windows ownership and access lists before handling private data.
- [`packages/pipeline/tests/test_creative_memory_windows.py:L1-L83`](https://github.com/Reality-Rode/core/blob/feat/creative-memory/packages/pipeline/tests/test_creative_memory_windows.py#L1-L83) — Exercise Windows permission checks using disposable fixtures.

## Why

A preference is useful when the next director can see the original constraints, rejected options and reasoning. Owners also need a way to correct or withdraw that choice without turning a single example into policy.

## Subsystem Impact

Supervised local access only. The operator verifies consent, rights and project membership. The profile ledger relies on OS account permissions. Windows access checks cover the rollout file and private storage. Expiry is applied on access. Source packets, media and backups retain their own retention requirements. No model injection, template export or access to private examples from Evals.

## Verification

- From `packages/pipeline`, `python -B -m pytest -q tests/test_creative_memory.py tests/test_creative_memory_windows.py tests/test_studio_memory.py tests/test_creative_memory_checks.py tests/test_studio_evaluation_cli.py tests/test_studio_review.py tests/test_workflow_access.py tests/test_workflow_recovery_checks.py` passed 85 tests on Windows.
- `python -B -m pipeline.creative_memory_checks` passed both isolated controls. An earlier test of an intentionally failing isolation check also reported withdrawal failure once. Twelve repetitions and the final integrated run returned the expected independent results.
- Verified a private default dashboard export contains all six passing recovery and memory controls and no private fixture markers. All inputs were synthetic.
