# Changelist

## Summary

P12A runs the same workflow twice with different jobs. One places a checkpoint in a fictional game room. The other reserves a slot in a fictional service calendar. Run `python -B -m pipeline.portability_checks` or open Quality checks → Cross-industry checks in the default organization.

## Changes

- [`docs/roadmap.md:L24`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/docs/roadmap.md#L24) — Track the first reproducible comparison and the remaining independent trials.
- [`docs/plans/portability.md:L1-L42`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/docs/plans/portability.md#L1-L42) — Explain how to reproduce each check and interpret the evidence.
- [`docs/metrics.md:L45`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/docs/metrics.md#L45) — Separate synthetic portability results from recorded performance.
- [`docs/plans/organization-runtime.md:L79`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/docs/plans/organization-runtime.md#L79) — Link the runtime validation plan to the cross-industry comparison.
- [`packages/pipeline/src/pipeline/portability_checks.py:L1-L298`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/portability_checks.py#L1-L298) — Exercise the shared controller with invalid submissions, restricted assignments, restart, revoked approvals, replay and independent readback.
- [`packages/pipeline/src/pipeline/portability_adapters.py:L1-L161`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/portability_adapters.py#L1-L161) — Validate and save one synthetic checkpoint or booking and compare the stored effect against independent expectations.
- [`packages/pipeline/src/pipeline/action_board.py:L17-L20`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/action_board.py#L17-L20), [`packages/pipeline/src/pipeline/action_board.py:L70-L80`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/action_board.py#L70-L80), [`packages/pipeline/src/pipeline/action_board.py:L131-L146`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/action_board.py#L131-L146), [`packages/pipeline/src/pipeline/action_board.py:L313-L370`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/action_board.py#L313-L370) — Share approval validation and journal replay while keeping the public entry point restricted to existing studio actions.
- [`packages/pipeline/src/pipeline/portability_approval.py:L1-L19`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/portability_approval.py#L1-L19) — Bind offline approvals to two fixed synthetic destinations.
- [`packages/pipeline/src/pipeline/dashboard_records.py:L38`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/dashboard_records.py#L38), [`packages/pipeline/src/pipeline/dashboard_records.py:L93-L112`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/dashboard_records.py#L93-L112), [`packages/pipeline/src/pipeline/dashboard_records.py:L158`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/dashboard_records.py#L158) — Give each check a stable title and purpose.
- [`packages/pipeline/src/pipeline/export_ui.py:L280-L289`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/src/pipeline/export_ui.py#L280-L289) — Include the six results only in the default export.
- [`dashboard/src/lib/checkLists.ts:L14`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/dashboard/src/lib/checkLists.ts#L14) — Group the new source under Cross-industry checks.
- [`dashboard/scripts/check-lists.test.mjs:L31-L34`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/dashboard/scripts/check-lists.test.mjs#L31-L34) — Check that source grouping keeps portability results separate.
- [`packages/pipeline/tests/test_portability_checks.py:L1-L93`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_portability_checks.py#L1-L93) — Detect bypassed permissions, crashes, silent no-ops, revoked requests and incorrect evidence.
- [`packages/pipeline/tests/test_portability_adapters.py:L1-L95`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_portability_adapters.py#L1-L95) — Check receiver input validation, durable replay and exact binding.
- [`packages/pipeline/tests/test_portability_approval.py:L1-L107`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_portability_approval.py#L1-L107) — Check offline approval scope and isolation from live actions.
- [`packages/pipeline/tests/test_portability_export.py:L1-L61`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_portability_export.py#L1-L61) — Check safe display labels and exclusion from other organizations and production metrics.
- [`packages/pipeline/tests/test_dashboard_sources.py:L8`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_dashboard_sources.py#L8), [`packages/pipeline/tests/test_dashboard_sources.py:L90`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_dashboard_sources.py#L90), [`packages/pipeline/tests/test_dashboard_sources.py:L125`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/packages/pipeline/tests/test_dashboard_sources.py#L125) — Preserve existing source counts when a new synthetic group is available.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/portability-checks/CHANGELIST.md#L1) — Record the scope and verification for this change.

## Why

A successful handoff can hide a permission bypass, an unapproved delivery or a missing effect. Changing the task while holding the workflow constant lets us test those failures before connecting real projects.

## Subsystem Impact

The benchmark runs in disposable local projects using mock workers and simulated owner decisions. Only six fixed results enter the default quality dashboard. Live actions, organization-specific exports, production scores and provider settings stay unchanged. Validation on another team’s scene and a separately owned non-code project remains open.

## Verification

- `python -B -m pipeline.portability_checks` returned identical JSON in two fresh runs. All six checks passed in both runs.
- All 22 portability tests passed. Independent fault injection confirmed that skipping permission enforcement fails all six checks and that a receiver failure cannot pass the scope check.
- The broader pipeline regression run passed 85 tests covering approvals, recovery, outcomes, exports, redaction and dashboard sources.
- `npm test` in `dashboard` passed all 62 tests. `npm run build` succeeded with a bundle size warning.
- A default organization export produced six passing portability checks. Headless Chromium rendered all six titles at 1360 and 390 pixels without horizontal overflow using the exported snapshot.
