# Changelist

## Summary

Keep RealityRode Engineering as the default team. Make Game Dev Studio the first specialized pilot and compare the two on the same playable changes. The roadmap now starts with outcome verification, organization isolation and behavioral adherence.

## Changes

- [`docs/roadmap.md:L1-L62`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/roadmap.md#L1-L62) Set the 14 priorities and define the decision to keep or expand the studio.
- [`docs/plans/game-dev-studio.md:L1-L63`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/game-dev-studio.md#L1-L63) Define the five roles, dash brief, Unity adapter and director review.
- [`docs/plans/organization-runtime.md:L1-L75`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/organization-runtime.md#L1-L75) Specify delegated authority, data boundaries, recovery and independent evidence.
- [`docs/plans/studio-benchmarks.md:L1-L86`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/studio-benchmarks.md#L1-L86) Separate an eight-prompt diagnostic from the proposed 36 playable attempts.
- [`docs/plans/startup-benchmark-plan.md:L1-L77`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/startup-benchmark-plan.md#L1-L77) Compare startup cost and behavior under a frozen baseline.
- [`docs/plans/path-aware-edits.md:L1-L30`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/path-aware-edits.md#L1-L30) Protect agent instructions while allowing assigned prose edits.
- [`docs/plans/generalist-role.md:L1-L24`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/generalist-role.md#L1-L24) Limit one-off routing to the scope the owner authorized.
- [`docs/plans/multi-organization-architecture.md:L1-L38`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/multi-organization-architecture.md#L1-L38) Separate the shipped template and resolver from remaining isolation and packaging work.
- [`README.md:L1-L145`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/README.md#L1-L145) Direct new readers to the roadmap, installation and session flow.
- [`docs/product-roadmap.md:L1-L16`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/product-roadmap.md#L1-L16) Archive the original waves and remove competing next steps.
- [`docs/architecture.md:L1-L18`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/architecture.md#L1-L18) Describe the current execution path separately from proposed controls.
- [`docs/metrics.md:L1-L29`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/metrics.md#L1-L29) Explain which results have independent labels.
- [`docs/baselines.md:L1-L27`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/baselines.md#L1-L27) Identify fixture thresholds and distinguish ceilings from floors.
- [`docs/injection-benchmark.md:L1-L67`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/injection-benchmark.md#L1-L67) Label historical counts and explain the development split.
- [`docs/experiment-loop.md:L1-L88`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/experiment-loop.md#L1-L88) Use the actual split sizes for campaign gates.
- [`docs/reviewed-routing.md:L1-L139`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/reviewed-routing.md#L1-L139) Correct missing-usage guidance for session handoffs.
- [`docs/ui-spec.md:L1-L35`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/ui-spec.md#L1-L35) Document the existing routes and distinguish future director review.
- [`dashboard/README.md:L1-L27`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/dashboard/README.md#L1-L27) Clarify local authoring and organization-specific data exports.
- [`packages/README.md:L1-L12`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/packages/README.md#L1-L12) Map the six package responsibilities to current sources.
- [`packages/knowledge/README.md:L1-L9`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/packages/knowledge/README.md#L1-L9) Replace the missing schema reference with working links.
- [`packages/runtime/README.md:L1-L31`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/packages/runtime/README.md#L1-L31) Use an explicit stub example and document tracing boundaries.
- [`CHANGELIST.md:L1-L46`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/CHANGELIST.md#L1-L46) Record the complete scope and verification for this PR.

## Why

A recorded session pass can include an unknown outcome. Before expanding automation, the owner needs evidence that the work happened, stayed in scope and met the brief. The studio lets us test those questions internally without requiring customer data.

## Subsystem Impact

Documentation only. The proposals cover organization permissions, recovery, startup cost, Unity playtests and creative review. No runtime policies, permissions, agent definitions, test cases or dashboard data change. The 36 playable attempts are planned.

## Verification

- `git diff --cached --check origin/main` passed.
- `git diff --cached --name-only origin/main` listed only the 22 Markdown files linked above.
- `python -B -c "from pathlib import Path; from pipeline.pr_changelist_hook import validate_changelist_content as check; assert not check(Path('CHANGELIST.md').read_text(encoding='utf8'))"` passed with the pipeline on PYTHONPATH.
- `python -B -m pytest -q packages/pipeline/tests/test_pr_changelist_hook.py packages/pipeline/tests/test_pr_changelist_wiring.py --tb=short` passed.
- Checked repository links, heading and line anchors, priority order, experiment counts and coverage of every changed file.
