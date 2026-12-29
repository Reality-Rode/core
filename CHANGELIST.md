## Summary

Speed up Studio proposal reviews and keep workflow, policy and role reads responsive during a preview. Review actions wait for the current preview to finish.

## Changes

- [`dashboard/server/authoringPlugin.ts:L332-L417`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/dashboard/server/authoringPlugin.ts#L332-L417) Route authenticated panel reads to separate document and preview workers. Start the first preview worker while loading the list.
- [`dashboard/server/catalogWorker.ts:L10-L40`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/dashboard/server/catalogWorker.ts#L10-L40) Manage bounded queues, process shutdown and response isolation for the JSON worker protocol.
- [`dashboard/src/lib/api.ts:L689-L692`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/dashboard/src/lib/api.ts#L689-L692) Forward cancellation signals to the proposal request.
- [`dashboard/src/pages/Studio.tsx:L1474-L1496`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/dashboard/src/pages/Studio.tsx#L1474-L1496) Show the selected summary immediately, offer retry on failure and cancel obsolete reads.
- [`dashboard/scripts/onboarding-server.test.mjs:L44-L84`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/dashboard/scripts/onboarding-server.test.mjs#L44-L84) Check authorization, identifier validation and abandoned requests.
- [`packages/pipeline/src/pipeline/authoring.py:L885-L942`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/packages/pipeline/src/pipeline/authoring.py#L885-L942) Resolve the selected organization on each read and preserve the CLI output rules. Count evaluation results from the existing traces.
- [`packages/pipeline/src/pipeline/injector.py:L785-L820`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/packages/pipeline/src/pipeline/injector.py#L785-L820) Share parsed documents within one private evaluation snapshot.
- [`packages/pipeline/tests/test_authoring.py:L649-L684`](https://github.com/Reality-Rode/core/blob/perf/studio-panel-reads/packages/pipeline/tests/test_authoring.py#L649-L684) Check source freshness, organization isolation and separate before and after scans.

## Why

Opening a record repeatedly started Python for organization validation and again for the read. Preview generation also ran duplicate evaluations and repeatedly scanned the same private copy of the knowledge tree. Reusing the interpreter and limiting each snapshot to one scan reduces that work while keeping reads fresh.

## Subsystem Impact

Studio's authenticated GET handlers use a dedicated document worker and up to two preview workers. Startup still affects the first list request. Closing a drawer drops queued work and lets active evaluations clean up their temporary directories. Authoring mutations stay on their existing paths.

## Verification

On the isolated PR branch with Node 24 and the repository Python environment, the following checks passed.

- From `dashboard`, `node --experimental-strip-types --test` with the test files listed in the package test script passed all 94 tests.
- From `dashboard`, `node node_modules/typescript/bin/tsc --noEmit` and `node node_modules/vite/bin/vite.js build` passed.
- `python -B -m pytest -q packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_org_authoring.py --tb=short` passed all 22 tests.
- `git diff --cached --check` passed.

A local middleware smoke test returned HTTP 200 for the proposal list and all three document kinds. Warm document reads took 11–61 ms. The initial cold list request took 10.3 seconds during concurrent checks. These are server timings on one machine.

The wider Python suite was run on the shared development checkout before isolating this branch. It reported 1,763 passes, one skip and five failures. Four reproduced with the original document loader in usage isolation, changelist policy wiring and startup benchmarks. A Git configuration failure passed on retry. The full suite was not repeated on this branch.
