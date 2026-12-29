## Summary

Fix the Economics dashboard with paired live reports, resilient refreshes and accurate per-turn token accounting.

## Changes

- [`dashboard/scripts/live-data.test.mjs:L420-L488`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/dashboard/scripts/live-data.test.mjs#L420-L488) Cover paired report refresh, atomic failure and retries.
- [`dashboard/server/liveDataPlugin.ts:L244-L265`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/dashboard/server/liveDataPlugin.ts#L244-L265) Export usage and economics together, validate both files, and expose failure state.
- [`dashboard/src/components/TokenLedger.tsx:L12-L27`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/dashboard/src/components/TokenLedger.tsx#L12-L27) Share typed ledger rows and exclude unavailable receipts from totals.
- [`dashboard/src/pages/Economics.tsx:L70-L105`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/dashboard/src/pages/Economics.tsx#L70-L105) Load reviewed runs and token ledger together with separate error and refresh handling.
- [`packages/pipeline/src/pipeline/economics.py:L81-L88`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/src/pipeline/economics.py#L81-L88) Keep economics export behavior available to the paired export path.
- [`packages/pipeline/src/pipeline/export_ui.py:L548-L558`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/src/pipeline/export_ui.py#L548-L558) Add the usage-only option to include the economics report.
- [`packages/pipeline/src/pipeline/usage.py:L169-L187`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/src/pipeline/usage.py#L169-L187) Scope receipts to sessions and external checkouts, deduplicate metered turns, and preserve fallback rows.
- [`packages/pipeline/tests/test_live_catalog.py:L174-L209`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/tests/test_live_catalog.py#L174-L209) Verify paired economics export and option constraints.
- [`packages/pipeline/tests/test_live_export_perf.py:L76-L138`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/tests/test_live_export_perf.py#L76-L138) Verify scoped indexing, scan reuse and cache handling.
- [`packages/pipeline/tests/test_usage.py:L234-L390`](https://github.com/Reality-Rode/core/blob/fix/economics-studio-71d9/packages/pipeline/tests/test_usage.py#L234-L390) Cover external checkout matching, invalid scope and unmatched meter fallback.

## Why

A named Studio with an external checkout could have direct tasks hidden when the external project was excluded and a receipt failed to match, regardless of workflow completion. Concurrent usage and economics requests were also slow. Paired exports let both reports share one snapshot, while scoped matching and turn deduplication keep the ledger complete without double counting.

## Subsystem Impact

The live dashboard data plugin serves usage and economics from a validated paired export. The Economics page and token ledger handle report errors and unavailable receipts. Pipeline exports and usage collection support external checkout scope and per-turn matching.

## Verification

- From `dashboard`, `npm test` — 109 passed.
- From `dashboard`, `npm run build` with Node 24 — passed.
- From `dashboard`, `node --experimental-strip-types --test scripts/live-data.test.mjs` — 15 passed.
- `python -B -m pytest -q packages/pipeline/tests/test_usage.py packages/pipeline/tests/test_live_export_perf.py packages/pipeline/tests/test_org_runtime.py` — 36 passed.
- `python -B -m pytest -q packages/pipeline/tests/test_live_catalog.py` — 11 passed.
- From `packages/pipeline`, `python -B -m pytest -q --tb=short tests/test_drafter.py` — 8 passed.
- `python -B -m pipeline.export_ui --repo <repo> --org <org> --out <private-dir> --usage-only --include-economics` — both reports verified and every session matched once per unique metered turn.
- Browser simulation — when a reviewed report failed, its standalone task remained searchable.
- A broader `python -B -m pytest -q --tb=line` run in `packages/pipeline` began before final implementation and showed failures. Focused reruns passed; there is no final result for the broader run.