## Summary

Keep the team picker, Studio and workflow views usable while the dashboard generates reports. Load usage receipts separately so accounting work only affects Economics.

## Changes

- [`dashboard/scripts/live-data.test.mjs:L7-L475`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/scripts/live-data.test.mjs#L7-L475) Exercise concurrent reads, invalidation, background refresh and isolated usage exports.
- [`dashboard/scripts/onboarding-server.test.mjs:L5-L45`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/scripts/onboarding-server.test.mjs#L5-L45) Verify scoped registry reuse behind authoring checks.
- [`dashboard/scripts/workflowRefresh.test.mjs:L4-L95`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/scripts/workflowRefresh.test.mjs#L4-L95) Cover catalog sharing, cancellation, history merging and compatibility reads.
- [`dashboard/server/authoringPlugin.ts:L2-L395`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/server/authoringPlugin.ts#L2-L395) Avoid redundant organization scans on authenticated reads.
- [`dashboard/server/catalogWorker.ts:L1-L103`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/server/catalogWorker.ts#L1-L103) Run bounded Python requests with separate queues for definitions and activity.
- [`dashboard/server/liveDataPlugin.ts:L1-L514`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/server/liveDataPlugin.ts#L1-L514) Serve scoped projections, refresh active reports in the background and isolate usage generation.
- [`dashboard/src/App.tsx:L1-L18`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/App.tsx#L1-L18) Load the selected route independently of other page bundles.
- [`dashboard/src/components/TeamExplorer.tsx:L16-L253`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/components/TeamExplorer.tsx#L16-L253) Use the same view selection when choosing data and rendering the explorer.
- [`dashboard/src/components/shell.tsx:L2-L200`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/components/shell.tsx#L2-L200) Render navigation while page code loads and request history only for views that need it.
- [`dashboard/src/components/TokenLedger.tsx:L3-L26`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/components/TokenLedger.tsx#L3-L26) Display the receipts already fetched by Economics instead of polling the same endpoint twice.
- [`dashboard/src/lib/api.ts:L332-L730`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/lib/api.ts#L332-L730) Allow cancellation when leaving a document, proposal or provider view.
- [`dashboard/src/lib/studioCatalog.ts:L1-L102`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/lib/studioCatalog.ts#L1-L102) Share in-flight catalog reads and support older static reports.
- [`dashboard/src/lib/useWorkflowSnapshot.ts:L3-L121`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/lib/useWorkflowSnapshot.ts#L3-L121) Manage separate catalog and activity refreshes and retain usable data during updates.
- [`dashboard/src/pages/Economics.tsx:L8-L201`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/pages/Economics.tsx#L8-L201) Load reviewed runs and usage independently and share one receipt snapshot.
- [`dashboard/src/pages/Knowledge.tsx:L8-L327`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/pages/Knowledge.tsx#L8-L327) Show documents while supply counts load and fetch proposals on demand.
- [`dashboard/src/pages/Studio.tsx:L25-L1218`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/dashboard/src/pages/Studio.tsx#L25-L1218) Use catalog definitions and defer proposal and provider requests to the relevant controls.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L317-L432`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/dashboard_export.py#L317-L432) Keep valid workflows and history available when a definition is invalid or retired.
- [`packages/pipeline/src/pipeline/export_ui.py:L6-L559`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/export_ui.py#L6-L559) Share projections and support separate live report and usage exports while preserving full CLI exports.
- [`packages/pipeline/src/pipeline/live_catalog.py:L1-L299`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/live_catalog.py#L1-L299) Build scoped definitions or activity without executing the full report suite.
- [`packages/pipeline/src/pipeline/orgs.py:L65`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/orgs.py#L65) Keep a broken organization manifest from blocking its neighbors.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L5-L896`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/role_injection_export.py#L5-L896) Reuse role evaluations within a single export.
- [`packages/pipeline/src/pipeline/usage.py:L11-L239`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/src/pipeline/usage.py#L11-L239) Skip unrelated transcript content and stop scanning when all scoped turns are found.
- [`packages/pipeline/tests/test_live_catalog.py:L1-L220`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/tests/test_live_catalog.py#L1-L220) Check parity, organization isolation, malformed inputs and independent exports.
- [`packages/pipeline/tests/test_live_export_perf.py:L4-L63`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/tests/test_live_export_perf.py#L4-L63) Verify evaluation reuse ends with the export.
- [`packages/pipeline/tests/test_usage.py:L29-L46`](https://github.com/Reality-Rode/core/blob/a048924e1b99468204aa8bfc1a0bfe5ad747dcd7/packages/pipeline/tests/test_usage.py#L29-L46) Check receipt accounting with large unrelated records and scoped lookups.

## Why

On a local checkout with linked history, a burst of report requests on main returned HTTP 503 after about 45 seconds under load. Navigation depended on the same export that ran checks, scanned usage logs and built historical reports. The new read paths separate those jobs and share work across simultaneous requests.

## Subsystem Impact

- The dashboard loads page code on demand. The live server runs separate scoped workers for team definitions and workflow history, warms active reports and invalidates cached data on configuration changes.
- Pipeline exports share evaluation results within one invocation. Standard CLI exports still include usage. Only the live server requests split exports.
- Named authoring reads can reuse the validated organization list. Named writes still validate against a fresh registry.

## Verification

- From `dashboard` with Node 24, `npm test` passed 104 tests and `npm run build` succeeded with existing Vite configuration warnings.
- From the repository root with the package source paths on PYTHONPATH, `python -B -m pipeline.ci_gate` passed both the policy and injection benchmark gates.
- `python -B -m pytest -q packages/pipeline/tests --tb=line` finished with 1,416 passed, one skipped and 22 warnings.
- `git diff --cached --check` passed.
- Local Chromium checks covered all 13 routes and their main sections, including valid role and trace details. A 28-visit sweep succeeded in each of two organizations. The final default sweep had no HTTP failures. With other tests running, the longest wait was 10.8 seconds for Economics.
- Two passes through all 11 sidebar links had zero failed responses or page exceptions. Median time to settle was 412 ms and the slowest transition was 5.04 seconds. On a fresh server, all 11 concurrent data requests succeeded within 9.8 seconds. These are local observations and depend on history size and machine load.
