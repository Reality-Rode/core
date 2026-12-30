## Summary

Approving a new Organization Manager workflow now assigns it to the proposing team when Studio allows that team to receive workflows. Owners can see who will have access and recover previously unassigned workflows.

## Changes

- [`dashboard/src/pages/Studio.tsx:L1795-L1827`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/dashboard/src/pages/Studio.tsx#L1795-L1827) Show current and proposed teams separately and let owners link eligible older workflows.
- [`dashboard/src/lib/workflowAssignment.ts:L6-L24`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/dashboard/src/lib/workflowAssignment.ts#L6-L24) Calculate the reviewed assignment and restrict manual recovery to the proposing team.
- [`dashboard/src/lib/api.ts:L558`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/dashboard/src/lib/api.ts#L558) Type the optional assignment flag on manager proposals.
- [`dashboard/src/lib/displayNames.ts:L63-L88`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/dashboard/src/lib/displayNames.ts#L63-L88) Use safe definition identifiers when a proposal lacks a display name.
- [`dashboard/scripts/studio-scope.test.mjs:L49-L101`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/dashboard/scripts/studio-scope.test.mjs#L49-L101) Cover the drawer, recovery eligibility, team isolation and label fallbacks.
- [`packages/pipeline/src/pipeline/organization_manager.py:L331-L424`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/src/pipeline/organization_manager.py#L331-L424) Bind new workflow membership to the reviewed proposal and recheck team eligibility at approval.
- [`packages/pipeline/src/pipeline/authoring.py:L923-L951`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/src/pipeline/authoring.py#L923-L951) Roll back team membership and the definition if promotion fails.
- [`packages/pipeline/src/pipeline/team_setup.py:L330-L368`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/src/pipeline/team_setup.py#L330-L368) Share the locked assignment logic with explicit Studio edits.
- [`packages/pipeline/src/pipeline/session_hook.py:L194-L204`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/src/pipeline/session_hook.py#L194-L204) Admit additional Studio workflows only for their mapped teams. Preserve the built-in delivery gates and enforce configured backward rework.
- [`packages/pipeline/src/pipeline/watchdog_profiles.py:L64-L75`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/src/pipeline/watchdog_profiles.py#L64-L75) List additional profiles without opening a directory session.
- [`packages/pipeline/tests/test_manager_session.py:L241-L320`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/tests/test_manager_session.py#L241-L320) Exercise the Studio template from staging through admission, rework and completion.
- [`packages/pipeline/tests/test_organization_manager.py:L92-L273`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/packages/pipeline/tests/test_organization_manager.py#L92-L273) Verify generic and concrete owners, fresh discovery, denied access, stale approvals and write rollback.
- [`docs/roadmap.md:L58`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/docs/roadmap.md#L58) Record the regression checks and separate the remaining session recovery issue.
- [`CHANGELIST.md:L1-L3`](https://github.com/Reality-Rode/core/blob/fix/team-promotion-53b/CHANGELIST.md#L1-L3) Document the scope and verification for this change.

## Why

The proposal recorded the proposing team but published only the definition. Changing the Markdown owner did not grant access. The Game Dev Studio session loader also rejected assigned workflows other than its built-in delivery workflow.

## Subsystem Impact

Studio shows membership before and after approval. The approval path checks the reviewed revision and updates the local team directory under the existing locks. Fixed rosters, already staged proposals and existing workflows keep their assignments. Directory admission checks team membership and step roles. The built-in game delivery workflow retains its seven steps. Stuck sessions and unrelated assignment blockers are tracked separately in [#79](https://github.com/Reality-Rode/core/issues/79).

## Verification

- `python -B -m pytest -p no:cacheprovider -q packages/pipeline/tests/test_organization_manager.py packages/pipeline/tests/test_manager_session.py --tb=short` passed 43 tests.
- `python -B -m pytest -p no:cacheprovider --tb=short -q packages/pipeline/tests/test_manager_session.py packages/pipeline/tests/test_watchdog_profiles.py packages/pipeline/tests/test_studio_handoff.py packages/pipeline/tests/test_team_admission.py` passed 58 tests.
- In `dashboard`, `npm test` passed 204 tests and `npm run build` passed. A separate browser check using synthetic responses verified assignment after approval and explicit recovery with no file diff.
- The broader sharded Python run had one unrelated thread timing failure. `python -B -m pytest -p no:cacheprovider -q packages/harness/tests/test_trial_evidence.py -k worker_thread_write_counts` passed both cases on rerun.
- The existing `node scripts/workflow-smoke.mjs --browser` fixture omitted server imports. With the missing modules supplied temporarily it timed out looking for `policy-smoke` before the proposal checks.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
