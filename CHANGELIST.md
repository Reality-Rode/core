## Summary

Studio shows which managed runs prevent a proposal from being approved. Operators can inspect the affected step, cancel a run after confirmation or copy a recovery prompt into chat. A cancelled run can start again under the current workflow when its saved scope and previous deliveries permit it.

## Changes

- [`packages/pipeline/src/pipeline/run_management.py:L1-L317`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/src/pipeline/run_management.py#L1-L317) Use a single dependency check for approval and the blocker list. Report stale workflows and enforce operator and version checks on cancellation.
- [`packages/pipeline/src/pipeline/authoring.py:L701-L741`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/src/pipeline/authoring.py#L701-L741) Check active runs while holding the organization lock before publishing a proposal.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L311-L316`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/src/pipeline/workflow_controller.py#L311-L316) Serialize new runs with publication so a run cannot start against an outdated review.
- [`packages/pipeline/src/pipeline/workflow_engine.py:L238`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/src/pipeline/workflow_engine.py#L238) Record whether the run is limited to planning so recovery preserves its scope.
- [`packages/pipeline/src/pipeline/run_restart.py:L1-L148`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/src/pipeline/run_restart.py#L1-L148) Restart a cancelled task under current permissions, check outstanding deliveries and reuse the replacement ID on retries.
- [`dashboard/server/authoringPlugin.ts:L17-L561`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/server/authoringPlugin.ts#L17-L561) Route local run requests through the authenticated Studio bridge with a fixed Python entry point.
- [`dashboard/src/lib/api.ts:L762-L794`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/src/lib/api.ts#L762-L794) Type the listing and cancellation requests and their responses.
- [`dashboard/src/lib/runControls.ts:L1-L37`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/src/lib/runControls.ts#L1-L37) Scope results by team and workflow and build copyable prompts from validated references.
- [`dashboard/src/components/RunControls.tsx:L1-L196`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/src/components/RunControls.tsx#L1-L196) Show run health and recovery actions, refresh while open and confirm cancellation against the displayed version.
- [`dashboard/src/pages/Studio.tsx:L701-L1814`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/src/pages/Studio.tsx#L701-L1814) Show blockers during proposal review and wait for a successful check before enabling approval.
- [`dashboard/src/pages/Workflow.tsx:L36-L368`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/src/pages/Workflow.tsx#L36-L368) Let operators find and manage runs from workflow history.
- [`packages/pipeline/tests/test_run_management.py:L1-L210`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/tests/test_run_management.py#L1-L210) Cover stale configuration, policy replacement chains, approval and scoped cancellation.
- [`packages/pipeline/tests/test_run_restart.py:L1-L255`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/packages/pipeline/tests/test_run_restart.py#L1-L255) Verify retry safety, team and task boundaries, ambiguous legacy runs and workflow changes.
- [`dashboard/scripts/run-management.test.mjs:L1-L193`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/scripts/run-management.test.mjs#L1-L193) Exercise the local endpoint, selection, approval gating and safe chat prompts.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/dashboard/package.json#L8) Run the new tests alongside the Watchdog tests added on main.
- [`docs/managed-run-recovery.md:L1-L54`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/docs/managed-run-recovery.md#L1-L54) Explain how to find blockers, cancel work and recover from chat.
- [`CHANGELIST.md:L1-L3`](https://github.com/Reality-Rode/core/blob/feat/run-management-7bf86a/CHANGELIST.md#L1-L3) Summarize the change and record verification for review.

## Why

A generic approval error left operators guessing which work to finish. Checking the current catalog and saved steps together also catches runs that depend on an earlier role or a superseded policy. A stale configuration is a reason to investigate. Reading the list never cancels work.

## Subsystem Impact

Studio and workflow history use a local organization-scoped endpoint. The pipeline shares a lock between approval and run creation. Cancellation preserves history and invalidates existing assignments. Restart creates a fresh run without inheriting approvals and refuses unresolved deliveries. Legacy snapshots with uncertain planning restrictions cannot silently expand into delivery.

## Verification

Tested the merge with `main` at `7182169` on Windows using Python 3.13 and Node 24.

- From `packages/pipeline`, ran `python -B -u -m pytest -vv --tb=short --disable-warnings -o cache_dir=<group-cache> --junitxml=<group-report> <group-files>` in eight disjoint groups covering all 134 test files. Matched every result against `python -B -m pytest --collect-only -q --disable-warnings -o cache_dir=<collection-cache>`. Of 1,757 cases, 1,756 passed and one POSIX execute-bit check skipped on Windows.
- From `dashboard`, ran the test command in `package.json` with `node --experimental-strip-types --test` and all 26 listed scripts. All 169 passed. `node ./node_modules/typescript/bin/tsc --noEmit` and `node ./node_modules/vite/bin/vite.js build --outDir <build-directory>` passed. The build includes the required assets and excludes local data.
- From the repository root, `python -B -m pipeline.ci_gate` passed the policy and injection gates. `python -B -m pipeline.export_ui --repo . --org default --out <export-directory>` wrote the UI data.
- `python -B -m unittest discover -s scripts -p 'test_publication_guard.py'` passed all eight tests. `git diff --cached --check origin/main` and `python -B scripts/publication_guard.py staged` passed.
