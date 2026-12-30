## Summary

Let authorized operators preview and start a team's assigned managed workflow from its project directory. Local admission now explains how to reach the controller when a workflow is already assigned.

## Changes

- [`packages/pipeline/src/pipeline/team_directories.py:L21-L150`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/team_directories.py#L21-L150) Track the team’s managed workflow IDs separately so upgrades preserve existing session bindings.
- [`packages/pipeline/src/pipeline/session_hook.py:L2907-L2959`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/session_hook.py#L2907-L2959) Check the project, workflow and operator, revalidate the directory assignment under locks and bind the team before invoking the controller. Direct local admission to the correct entry point.
- [`packages/pipeline/src/pipeline/project_onboarding.py:L25-L42`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/src/pipeline/project_onboarding.py#L25-L42) Explain how to continue an assignment or request a new managed run and when to record a local session.
- [`packages/pipeline/tests/test_team_admission.py:L212-L294`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/tests/test_team_admission.py#L212-L294) Cover a team sharing a workflow with another team, a real preview and start, and rejected requests without session creation.
- [`packages/pipeline/tests/test_project_onboarding.py:L57-L60`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/packages/pipeline/tests/test_project_onboarding.py#L57-L60) Check the generated instructions for managed workflows and failed admission.
- [`docs/ui-spec.md:L97-L105`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/docs/ui-spec.md#L97-L105) Describe controller access from a mapped project.
- [`CHANGELIST.md:L1-L28`](https://github.com/Reality-Rode/core/blob/fix/team-workflow-admission-3097/CHANGELIST.md#L1-L28) Record this change and verification.

## Why

Directory routing discarded managed workflow IDs before checking an explicit request. This made an assigned workflow look unavailable, while the controller rejected even authorized launches from the same folder. Recording then failed because the local session never existed.

## Subsystem Impact

Only explicit preview and start requests can use this path. Existing rollout, operator, policy and team checks still apply. Session defaults, managed dispatch and organization data stay unchanged.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_project_onboarding.py` — 17 passed with package source directories on `PYTHONPATH`.
- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_team_admission.py -k directory_controller` — 2 passed after moving the test project outside the harness.
- `python -B -m pytest -q --tb=line packages/pipeline/tests/test_guided_upgrade.py::test_upgrade_is_reviewed_preserves_project_and_is_repeat_safe packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_project_onboarding.py` — 18 passed, including the guided upgrade regression found and fixed during full-suite testing.
- `git diff --check` — passed.
