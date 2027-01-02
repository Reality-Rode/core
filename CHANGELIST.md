## Summary

Teams in the same organization can use different local Git checkouts. The team directory editor saves an optional checkout with the folders that select the team.

## Changes

- [`packages/pipeline/src/pipeline/team_directories.py:L90-L323`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/src/pipeline/team_directories.py#L90-L323) Store a checkout with its directory list and validate the local Git root, assignment, ownership and worktree registration.
- [`packages/pipeline/src/pipeline/session_hook.py:L854-L901`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/src/pipeline/session_hook.py#L854-L901) Use passive Git reads and refuse unverifiable team baselines.
- [`packages/pipeline/src/pipeline/session_hook.py:L4290-L4955`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/src/pipeline/session_hook.py#L4290-L4955) Resolve local sessions against their own checkout, preserve open unassigned sessions and reject stale bindings and managed overrides.
- [`packages/pipeline/src/pipeline/manager_session.py:L94-L112`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/src/pipeline/manager_session.py#L94-L112) Retain the external project boundary during manager admission.
- [`packages/pipeline/src/pipeline/organization_manager.py:L68-L72`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/src/pipeline/organization_manager.py#L68-L72) Recheck the project boundary when editing proposals.
- [`dashboard/src/components/TeamDirectories.tsx:L13-L146`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/dashboard/src/components/TeamDirectories.tsx#L13-L146) Edit the optional Git root alongside directory paths and preserve drafts on version conflicts.
- [`dashboard/src/lib/api.ts:L787-L802`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/dashboard/src/lib/api.ts#L787-L802) Exchange optional team checkout paths with the local authoring API.
- [`packages/pipeline/tests/test_team_repositories.py:L1-L155`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/packages/pipeline/tests/test_team_repositories.py#L1-L155) Exercise two repositories, worktrees, rework, ownership checks, legacy clients and stale settings.
- [`dashboard/tests/team-repositories.test.ts:L1-L30`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/dashboard/tests/team-repositories.test.ts#L1-L30) Check read, change and clear requests against the selected organization.
- [`docs/team-repositories.md:L1-L27`](https://github.com/Reality-Rode/core/blob/feat/team-repository-routing/docs/team-repositories.md#L1-L27) Explain setup, Git scope, recovery and rollback.

## Why

A chat could select the right team yet check edits in the organization's website repository. A workspace containing several worktrees also needs to distinguish the selected team's main checkout from its registered working copies.

## Subsystem Impact

The private operator registry, session routing, Git checks and Studio directory editor change together. Existing directory lists retain their behavior. Managed runs and organization authoring remain scoped to their existing project. No organization definitions or runtime data are included.

## Verification

- From `dashboard`, `npm ci --ignore-scripts --no-audit --no-fund`, `npm run build` and `npm test` succeeded with 405 tests passing.
- From `dashboard`, `node --experimental-strip-types --test tests/team-repositories.test.ts` passed.
- Root `python -B -m pytest -q --tb=short` encountered a duplicate test_store module during collection. Running `python -B -m pytest -q --tb=line` per package as in CI passed 271 tests in runtime, knowledge, harness, metrics and closedloop.
- From `packages/pipeline`, `python -B -m pytest -q --tb=short tests/test_team_repositories.py` passed all 5 tests after isolating the fixture's Git discovery and correcting its harness scope.
- The full pipeline run and broader regression rerun are in progress. Keep this PR in draft pending verification, review and security review.
