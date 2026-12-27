# Economics dashboard and reviewed routing

## Summary

Show direct session usage, routed work, provider pricing and review outcomes in a searchable economics dashboard.

## Changes

- [`.gitignore`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/.gitignore#L1-L51) — Update the economics workflow and supporting coverage.
- [`dashboard/server/liveDataPlugin.ts`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/dashboard/server/liveDataPlugin.ts#L1-L256) — Update the economics workflow and supporting coverage.
- [`dashboard/src/App.tsx`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/dashboard/src/App.tsx#L1-L40) — Update the economics workflow and supporting coverage.
- [`dashboard/src/components/TokenLedger.tsx`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/dashboard/src/components/TokenLedger.tsx#L1-L77) — Update the economics workflow and supporting coverage.
- [`dashboard/src/components/shell.tsx`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/dashboard/src/components/shell.tsx#L1-L131) — Update the economics workflow and supporting coverage.
- [`dashboard/src/pages/Economics.tsx`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/dashboard/src/pages/Economics.tsx#L1-L144) — Update the economics workflow and supporting coverage.
- [`docs/reviewed-routing.md`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/docs/reviewed-routing.md#L1-L140) — Update the economics workflow and supporting coverage.
- [`evals/verify_indexed.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/evals/verify_indexed.py#L1-L13) — Update the economics workflow and supporting coverage.
- [`evals/verify_missing_ids.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/evals/verify_missing_ids.py#L1-L13) — Update the economics workflow and supporting coverage.
- [`knowledge/policy-native-delegation.md`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/knowledge/policy-native-delegation.md#L1-L16) — Update the economics workflow and supporting coverage.
- [`knowledge/roles/role-coordinator.md`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/knowledge/roles/role-coordinator.md#L1-L16) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/economics.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/economics.py#L1-L98) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/export_ui.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/export_ui.py#L1-L476) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/native_handoff.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/native_handoff.py#L1-L173) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/pricing.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/pricing.py#L1-L127) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/routing.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/routing.py#L1-L257) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/session_hook.py#L1-L1777) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/src/pipeline/usage.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/src/pipeline/usage.py#L1-L192) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/tests/conftest.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/conftest.py#L1-L18) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/tests/test_native_handoff.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/test_native_handoff.py#L1-L57) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/tests/test_pricing.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/test_pricing.py#L1-L42) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/tests/test_routing.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/test_routing.py#L1-L122) — Update the economics workflow and supporting coverage.
- [`packages/pipeline/tests/test_usage.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/test_usage.py#L1-L46) — Update the economics workflow and supporting coverage.

- [`packages/pipeline/tests/test_pr_changelist_wiring.py`](https://github.com/Reality-Rode/core/blob/feat/economics-routing-dashboard/packages/pipeline/tests/test_pr_changelist_wiring.py#L110) — Verify policy wiring independently of list order.

## Why

Operators need to inspect task outcomes and estimated usage costs without scrolling through every run.

## Subsystem Impact

Dashboard, pipeline, role injection, provider pricing and native handoff.

## Verification

- Targeted pipeline tests and dashboard production build. See the PR description for results.
- Real native worker and reviewer run recorded as route-8516859c85bb.
