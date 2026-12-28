## Summary

Keep dashboard tabs responsive while live telemetry refreshes. In a local replay of the reported request pattern, warm Knowledge and Proposals requests fell from 4.35 seconds to 22–23 milliseconds. The first load still waits for a complete snapshot.

This PR builds on #28 and targets `feat/studio-evaluation` to isolate the dashboard changes.

## Changes

- [`dashboard/server/liveDataPlugin.ts:L8-L420`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/dashboard/server/liveDataPlugin.ts#L8-L420) shares asynchronous organization lookups and exports, prewarms the default organization, and publishes complete snapshots. Host and Origin checks cover static data routes too.
- [`dashboard/scripts/live-data.test.mjs:L1-L273`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/dashboard/scripts/live-data.test.mjs#L1-L273) covers concurrent requests, updates during export, expiry, failures, tenant isolation, and cleanup.
- [`packages/pipeline/src/pipeline/export_ui.py:L38-L75`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/packages/pipeline/src/pipeline/export_ui.py#L38-L75) limits frontmatter reuse to one export.
- [`packages/pipeline/src/pipeline/injector.py:L1-L64`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/packages/pipeline/src/pipeline/injector.py#L1-L64) parses matching YAML once and returns independent copies to callers.
- [`packages/pipeline/src/pipeline/usage.py:L115-L230`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/packages/pipeline/src/pipeline/usage.py#L115-L230) indexes each run log once per collection and skips transcript discovery when a scoped organization has no eligible turns.
- [`packages/pipeline/tests/test_live_export_perf.py:L1-L133`](https://github.com/Reality-Rode/core/blob/9c77bbd083a71532bafb799a20b90cbe39a5166c/packages/pipeline/tests/test_live_export_perf.py#L1-L133) checks cache isolation, session and turn matching, and updates across collections.

## Why

Each concurrent dashboard request ran a synchronous Python organization lookup. These calls blocked unrelated requests, while overlapping exports repeated YAML parsing and log scans. A burst of six requests reproduced a 24.8-second wait on the parent branch.

## Subsystem Impact

The Vite development server serves a recent, complete snapshot while one refresh runs per organization. Telemetry writes trigger a background refresh. Requests recheck after five seconds to pick up linked worktree changes. A snapshot older than 60 seconds cannot satisfy a request. Knowledge and configuration changes invalidate affected snapshots immediately. The pipeline keeps the existing export schema and command line.

## Verification

Local HTTP timings on the same machine, measured against #28 at `285080b` and the final implementation. Times measure data requests, excluding browser rendering.

| Request pattern | Before | After |
| --- | ---: | ---: |
| Cold Knowledge and Proposals burst | 24.82 s | 6.88 s |
| Warm Knowledge and Proposals requests | 4.35 s | 22–23 ms |
| Eight datasets after the refresh interval | 8.32 s | 116 ms |

All 24 rapid requests returned HTTP 200, with a maximum latency of 117 ms. A linked worktree update appeared during 15 consecutive successful reads. With Python unavailable, live routes returned 503 and static assets remained available.

- From `dashboard/`, `node --test scripts/live-data.test.mjs` passed all six tests on Node 22.
- From `dashboard/`, `npm run build` and `npm run smoke` passed. Vite reported configuration and bundle-size warnings.
- From `dashboard/`, `./node_modules/.bin/tsc.cmd --noEmit --strict --skipLibCheck --target es2022 --module esnext --moduleResolution bundler --types node server/liveDataPlugin.ts` passed.
- With the worktree package source directories on `PYTHONPATH`, `python -B -m pytest -q --tb=line` passed 801 tests in `packages/pipeline/` and 193 across the other five packages. The pipeline run started before the new test file was collected.
- From the repository root, `python -B -m pytest -q --tb=line packages/pipeline/tests/test_live_export_perf.py` passed the three new regressions separately. `python -B -m pipeline.ci_gate` passed the policy and injection gates.
