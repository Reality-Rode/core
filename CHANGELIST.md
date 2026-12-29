## Summary

Studio now shows which agent needs to stop, why Watchdog intervened and what the agent should do next. Operators can adjust warning and reset thresholds and monitor frequency for each workflow and role. Changing a limit leaves existing stops in place.

## Changes

- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/package.json#L8) Include Watchdog coverage in the dashboard test command.
- [`dashboard/scripts/watchdog.test.mjs:L1-L140`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/scripts/watchdog.test.mjs#L1-L140) Check role scoping, request validation and access to local settings.
- [`dashboard/server/authoringPlugin.ts:L421-L532`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/server/authoringPlugin.ts#L421-L532) Route authenticated, organization-specific Watchdog reads and updates through the local authoring server.
- [`dashboard/src/components/WatchdogPanel.tsx:L1-L309`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/src/components/WatchdogPanel.tsx#L1-L309) Surface warnings, required stops, recovery steps and a shortcut to the affected role’s limits.
- [`dashboard/src/lib/studioRequest.ts:L21`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/src/lib/studioRequest.ts#L21) Reuse Studio’s authenticated request helper for Watchdog.
- [`dashboard/src/lib/watchdog.ts:L1-L64`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/src/lib/watchdog.ts#L1-L64) Validate thresholds, filter by team and separate current alerts from completed sessions.
- [`dashboard/src/pages/Studio.tsx:L951-L952`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/dashboard/src/pages/Studio.tsx#L951-L952) Show the panel in Studio for the selected organization and team.
- [`docs/studio-watchdog.md:L1-L95`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/docs/studio-watchdog.md#L1-L95) Explain how to change a role’s settings, report progress and resume a ticket.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L26-L631`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/src/pipeline/git_enforcement.py#L26-L631) Bound passive Git commands, return specific inspection errors and reuse the checked snapshot to avoid redundant hashing.
- [`packages/pipeline/src/pipeline/session_hook.py:L558-L2742`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/src/pipeline/session_hook.py#L558-L2742) Preserve ownership and the baseline across recovery, return checkpoint and policy changes, and classify failed Git checks separately.
- [`packages/pipeline/src/pipeline/watchdog.py:L197-L553`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/src/pipeline/watchdog.py#L197-L553) Keep the last measured context, recognize advancing work and retain the original cause of a stop.
- [`packages/pipeline/src/pipeline/watchdog_profiles.py:L1-L197`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/src/pipeline/watchdog_profiles.py#L1-L197) Persist validated settings locally for one workflow and role, and return redacted session summaries.
- [`packages/pipeline/tests/test_git_enforcement.py:L39-L349`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/tests/test_git_enforcement.py#L39-L349) Exercise binary outputs, missing files, timeouts and unauthorized changes.
- [`packages/pipeline/tests/test_watchdog_profiles.py:L1-L229`](https://github.com/Reality-Rode/core/blob/3ca4526fcdb0c3bd1bb538830879ea73f1ddc804/packages/pipeline/tests/test_watchdog_profiles.py#L1-L229) Exercise recovery with 81 files, policy changes, scope isolation and the reset requirement.

## Why

Long creative tasks can involve many requests and repeated checks on the same render. Cumulative inputs can overstate the active context, and repeated polls can represent real progress. A separate Git inspection failure can also prevent recording valid work. Operators need to see which condition requires action.

## Subsystem Impact

The session hook applies organization-local profiles at the next check. Studio tickets retain their assignment and baseline through compaction and re-admission. Agents can provide milestone notes and progress counters. Existing loop, fan-out, scope and Git safeguards remain active. The desktop authoring API exposes summaries without task text, checkpoint notes or raw events. Managed workflows keep their separate controller.

## Verification

- In `packages/pipeline`, `python -B -m pytest -q tests/test_watchdog_profiles.py tests/test_watchdog.py tests/test_team_admission.py tests/test_studio_handoff.py tests/test_git_enforcement.py --tb=short` passed 135 tests.
- In the same directory, `python -B -m pytest -q --tb=line` during development reported 1,707 passes, one skip and three failures. The subsequent run of `python -B -m pytest -q tests/test_watchdog_profiles.py tests/test_watchdog.py tests/test_guided_setup.py::test_guided_project_first_chat tests/test_automatic_onboarding.py::test_distinct_live_clients_for_both_starters tests/test_git_enforcement.py::test_passive_check_turn_compares_many_assigned_binary_assets --tb=short` passed all 92 tests, including all three earlier failures.
- After replacing a fixture measurement with a round synthetic value, `python -B -m pytest -q tests/test_watchdog_profiles.py --tb=short` passed all 23 tests.
- In `dashboard`, `npm test` passed all 163 tests and `npm run build` completed under Node 24.
- A local browser check confirmed that saving a higher limit and restoring defaults kept a previous stop visible with its original threshold.
- `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
