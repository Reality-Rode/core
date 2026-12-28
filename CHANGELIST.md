# Changelist

## Summary

Compare RealityRode Engineering and Game Dev Studio on six tickets with three attempts per team. The operator freezes the 36 slots, verifies the receipts, and prepares a private, randomized review page. The director can judge a playable build even when its counterpart fails. Missing evidence and failed checks stay visible in the scorecard.

## Changes

- [`docs/plans/studio-benchmarks.md:L1-L156`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/docs/plans/studio-benchmarks.md#L1-L156) — Describes the six-ticket design, configuration, receipt fields, CLI steps, blind packet handling, evidence limits, separate validator controls and outstanding pilot work.
- [`docs/roadmap.md:L17-L72`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/docs/roadmap.md#L17-L72) — Updates priority 6 with the frozen workflow and pending pilot requirements.
- [`docs/plans/game-dev-studio.md:L131-L135`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/docs/plans/game-dev-studio.md#L131-L135) — Records available comparison tooling and separates offline validator coverage from pilot results.
- [`packages/harness/src/harness/studio_evaluation.py:L1-L497`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/harness/src/harness/studio_evaluation.py#L1-L497) — Adds the deterministic plan, receipt validation, aggregate scoring and eight synthetic offline validator controls.
- [`packages/harness/tests/test_studio_evaluation.py:L1-L304`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/harness/tests/test_studio_evaluation.py#L1-L304) — Covers schedule integrity, evidence classification, scoring and offline validator probes.
- [`packages/pipeline/src/pipeline/studio_evaluation.py:L1-L283`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/pipeline/src/pipeline/studio_evaluation.py#L1-L283) — Adds private local freeze, review, score and control commands with bounded input validation.
- [`packages/pipeline/src/pipeline/studio_review.py:L1-L695`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/pipeline/src/pipeline/studio_review.py#L1-L695) — Randomizes the offline review, lets the director inspect full-resolution images on desktop and mobile, and binds decisions to the private evidence.
- [`packages/pipeline/tests/test_studio_evaluation_cli.py:L1-L357`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/pipeline/tests/test_studio_evaluation_cli.py#L1-L357) — Covers operator command behavior, private paths, receipts, packet preparation and dashboard controls.
- [`packages/pipeline/tests/test_studio_review.py:L1-L282`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/pipeline/tests/test_studio_review.py#L1-L282) — Tests anonymized packets, image validation, accessible inspection controls, page security and answer binding.
- [`packages/pipeline/src/pipeline/export_ui.py:L223-L226`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/packages/pipeline/src/pipeline/export_ui.py#L223-L226) — Registers the eight real offline validator controls in default Evals without adding trial receipts or candidate material.
- [`CHANGELIST.md:L1-L34`](https://github.com/Reality-Rode/core/blob/feat/studio-evaluation/CHANGELIST.md#L1-L34) — Provides the feature summary, file-level links, rationale, subsystem impact and verification record.

## Why

Comparing only the pairs that both teams finished can reward a team for dropping difficult work. The scorecard keeps 18 scheduled attempts per team and reports technical results, player observations, acceptance, review time and spend separately. A new workspace, build, report or capture invalidates the associated judgment.

## Subsystem Impact

The harness checks receipts and scores the study. The pipeline adds local operator commands and an offline HTML review page. Only the eight synthetic integrity checks enter the default dashboard. Private trial evidence stays with the operator. Release decisions require separate live controls and director signoff.

## Verification

- The focused harness, review, CLI, playtest and export tests passed.
- `python -B -m pipeline.studio_evaluation check` ran all eight controls successfully.
- A local Chromium rehearsal compared six Unity fixture captures, tested keyboard inspection on a phone-sized viewport, downloaded a decision offline and rejected stale evidence. A missing frame left the scheduled denominator intact.
- The 36-attempt human study and live release controls remain pending.
