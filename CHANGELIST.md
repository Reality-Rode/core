## Summary

Restore explicit Game Delivery specialist tickets with bounded paths. Let authorized operators preview and start a team's assigned managed workflow from its project directory. Local admission now explains how to reach the controller when a workflow is already assigned.

## Changes

- [`packages/pipeline/src/pipeline/team_directories.py:L21-L150`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/team_directories.py#L21-L150) Track the team’s managed workflow IDs separately so upgrades preserve existing session bindings.
- [`packages/pipeline/src/pipeline/session_hook.py:L758-L3033`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/session_hook.py#L758-L3033) Validate specialist membership and path claims on admission and recovery. Bind authorized controller requests to the current team under locks.
- [`packages/pipeline/src/pipeline/project_onboarding.py:L25-L42`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/project_onboarding.py#L25-L42) Explain how to continue an assignment or request a new managed run and when to record a local session.
- [`packages/pipeline/tests/test_team_admission.py:L212-L389`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/tests/test_team_admission.py#L212-L389) Cover shared workflows, preview and start, specialist tickets, read-only work, revocation and path isolation.
- [`packages/pipeline/tests/test_project_onboarding.py:L57-L60`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/tests/test_project_onboarding.py#L57-L60) Check the generated instructions for managed workflows and failed admission.
- [`docs/ui-spec.md:L97-L107`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/docs/ui-spec.md#L97-L107) Describe specialist admission and controller access from a mapped project.
- [`CHANGELIST.md:L1-L29`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/CHANGELIST.md#L1-L29) Record this change and verification.

## Why

Role selection considered only the seven regular steps, even for explicitly configured specialists. Directory routing discarded managed workflow IDs before checking an explicit request. This made an assigned workflow look unavailable, while the controller rejected even authorized launches from the same folder. Recording then failed because the local session never existed.

## Subsystem Impact

Game Delivery recognizes explicitly named ticket roles without changing the seven steps. Tickets with no assigned paths stay read-only. Only explicit preview and start requests can use the managed directory entry point. Existing rollout, operator, policy and team checks still apply. Session defaults, managed dispatch and organization data stay unchanged.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_project_onboarding.py` — 17 passed with package source directories on `PYTHONPATH`.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_team_admission.py -k directory_controller` — 2 passed after moving the test project outside the harness.
- `python -B -m pytest -q --tb=line packages/pipeline/tests/test_guided_upgrade.py::test_upgrade_is_reviewed_preserves_project_and_is_repeat_safe packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_project_onboarding.py` — 18 passed, including the guided upgrade regression found and fixed during full-suite testing.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_team_admission.py -k specialist` — 4 passed, including both artist scopes and read-only enforcement.
- `git diff --check` — passed.
