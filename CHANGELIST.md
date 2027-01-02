## Summary

Show local steps and distinct instructions for a Codex chat and a standalone session. Keep managed previews and starts on the existing protected controller.

Refs #281. Draft pending independent review and required checks.

## Changes

- [`dashboard/src/components/WorkflowSetup.tsx:L8-L458`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/dashboard/src/components/WorkflowSetup.tsx#L8-L458) Render local steps and admission guidance and reserve the managed start action for a matching managed preview.
- [`dashboard/src/pages/Studio.tsx:L1483-L1484`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/dashboard/src/pages/Studio.tsx#L1483-L1484) Pass the scoped map, catalog and installed teams to the planner.
- [`dashboard/src/lib/workflowPlanner.ts:L1-L101`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/dashboard/src/lib/workflowPlanner.ts#L1-L101) Validate the current selection, route preview requests and explain managed refusals.
- [`dashboard/scripts/workflowPlanner.test.mjs:L1-L106`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/dashboard/scripts/workflowPlanner.test.mjs#L1-L106) Check both modes, credential outcomes and stale or unavailable choices.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/dashboard/package.json#L8) Include the planner checks in the dashboard suite.
- [`docs/roadmap.md:L60`](https://github.com/Reality-Rode/core/blob/fix/studio-local-planner-routing/docs/roadmap.md#L60) Track local planning separately from managed execution.

## Why

A local selection entered the managed planner. It required an operator credential and then failed team resolution even for an authorized operator.

## Subsystem Impact

The planner distinguishes explicit local and managed choices, checks the team and visible catalog, and rejects unavailable definitions. The controller and its authorization policy are unchanged.

## Verification

- `cd dashboard` and `npm ci --ignore-scripts --no-audit --no-fund --prefer-offline` installed the locked dependencies on Node 24.22.1.
- `node --experimental-strip-types --test scripts/workflowPlanner.test.mjs` passed all 5 focused tests.
- `npm test` passed all 410 tests. `npm run build` passed TypeScript and the production build with a Vite warning about future configuration loading.
- An isolated Chromium check rendered the planner with synthetic team definitions. Selecting local showed the role sequence, preflight and feature instructions without a managed request. A managed selection made one preview request and showed recovery for REFUSE_OPERATOR. Neither selection started a run.
- After splitting the instructions, `node node_modules/typescript/bin/tsc --noEmit` and the 5 focused tests passed. Chromium verified both command paths and next-turn guidance. The Codex command depends on #284.
- `git diff --check` passed.
