# Transfer workflows and teams across organizations in Studio

## Summary

Choose a workflow or team in All teams → Studio → Workflows to download one reviewable file. The receiving organization can inspect dependencies, see conflicts and approve the local import. This PR includes the role and policy transfer foundation, which was absent from main.

## Changes

- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/package.json#L8) Run pack tests with the dashboard suite.
- [`dashboard/scripts/organization-pack.test.mjs:L1-L133`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/scripts/organization-pack.test.mjs#L1-L133) Verify downloads, previews, team and workflow identity, and path approval.
- [`dashboard/scripts/pack-transfer.test.mjs:L1-L27`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/scripts/pack-transfer.test.mjs#L1-L27) Check loopback, authorization, method and organization boundaries.
- [`dashboard/server/authoringPlugin.ts:L385-L502`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/server/authoringPlugin.ts#L385-L502) Route authenticated, size-limited pack requests to local authoring.
- [`dashboard/src/components/PackReview.tsx:L1-L216`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/src/components/PackReview.tsx#L1-L216) Show included definitions, renames and required path approvals.
- [`dashboard/src/lib/organizationPack.ts:L1-L101`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/src/lib/organizationPack.ts#L1-L101) Read UTF-8 files and validate transfer responses.
- [`dashboard/src/pages/Studio.tsx:L315-L1340`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/dashboard/src/pages/Studio.tsx#L315-L1340) Expose import and export in Studio, including the team list.
- [`docs/organization-packs.md:L1-L41`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/docs/organization-packs.md#L1-L41) Document what transfers and how to use it.
- [`packages/pipeline/src/pipeline/authoring.py:L614-L1017`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/authoring.py#L614-L1017) Dispatch local pack operations and guard incomplete imports.
- [`packages/pipeline/src/pipeline/live_catalog.py:L249-L264`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/live_catalog.py#L249-L264) Keep interrupted imports out of Studio catalog results.
- [`packages/pipeline/src/pipeline/organization_pack.py:L1-L956`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/organization_pack.py#L1-L956) Resolve dependencies, validate files, plan destination IDs and recover interrupted writes.
- [`packages/pipeline/src/pipeline/pack_workflow.py:L1-L187`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/pack_workflow.py#L1-L187) Validate workflow metadata and rewrite participant and policy references.
- [`packages/pipeline/src/pipeline/session_hook.py:L169-L1288`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/session_hook.py#L169-L1288) Refuse legacy admission during incomplete library writes.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L222-L243`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/src/pipeline/workflow_controller.py#L222-L243) Guard managed catalog reads against incomplete imports.
- [`packages/pipeline/tests/test_organization_pack.py:L1-L324`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/tests/test_organization_pack.py#L1-L324) Cover version 1 transfer, privacy, stale previews and rollback.
- [`packages/pipeline/tests/test_pack_transfer.py:L1-L115`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/tests/test_pack_transfer.py#L1-L115) Check the artist round trip through authoring, workflow selection and injection.
- [`packages/pipeline/tests/test_pack_workflow.py:L1-L166`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/tests/test_pack_workflow.py#L1-L166) Exercise legacy returns, managed checks, worker paths and communication edges.
- [`packages/pipeline/tests/test_team_pack.py:L1-L289`](https://github.com/Reality-Rode/core/blob/1c6dba64fb2f0ba46e4bc4b645d2c0cfe00d71bd/packages/pipeline/tests/test_team_pack.py#L1-L289) Verify team and workflow imports, conflict handling, path approval and recovery.

## Why

A team can reuse a working setup without reconstructing step assignments, required policies and review rules by hand. Shared definitions appear once. Conflicts keep the receiving team’s current definitions intact.

## Subsystem Impact

Studio and local authoring now support version 1 role and policy packs and version 2 workflow and team packs. The importer preserves fixed rosters, recomputes derived membership and rewrites structured references. Built-in safeguards come from the destination. The receiving owner must separately approve managed path assignments. No workflow starts on import. Catalog and admission checks block access to an interrupted transfer until local recovery.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_pack.py packages/pipeline/tests/test_organization_pack.py packages/pipeline/tests/test_pack_workflow.py packages/pipeline/tests/test_pack_transfer.py packages/pipeline/tests/test_live_catalog.py packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_workflow_controller.py --tb=short` passed all 88 tests.
- In dashboard, `npm ci`, `npm test` and `npm run build` succeeded on Node 24. All 128 tests passed.
- Playwright verified a synthetic team and a standalone workflow in separate organizations. A managed workflow stayed blocked until its path assignments were approved. Each imported item appeared after reload.
- Before integrating the latest main, `python -B -m pytest -q --tb=line` in each of the six package directories reported 1,733 passed and one skipped. The pack and recovery tests added during that run are included in the focused run above.
- After merging main, the focused command above with `packages/pipeline/tests/test_usage.py packages/pipeline/tests/test_live_export_perf.py` added passed 111 tests. `python -B -m unittest discover -s scripts -p test_publication_guard.py` passed all eight tests. `python -B scripts/publication_guard.py range <head-sha> <base-sha>` passed.
- `git diff --cached --check` passed.
