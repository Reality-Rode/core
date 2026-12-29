# Generate tagged teams and review workflow channels in guided setup

## Summary

Create a project from a short description, then review its roles, policies, tags and message permissions before anything is installed. Existing guided teams can preview and confirm an upgrade without changing the workflow used by new chats in their project folder.

## Changes

- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/package.json#L8) Run the wizard checks with the dashboard test suite.
- [`dashboard/scripts/onboarding-server.test.mjs:L21-L122`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/scripts/onboarding-server.test.mjs#L21-L122) Check authentication, organization boundaries, methods and job headers on setup routes.
- [`dashboard/scripts/project-wizard.test.mjs:L1-L49`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/scripts/project-wizard.test.mjs#L1-L49) Check review completeness, the plan payload and job isolation.
- [`dashboard/scripts/teamMap.test.mjs:L1-L176`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/scripts/teamMap.test.mjs#L1-L176) Check paired workflow detection and respect explicit map, history and team selections.
- [`dashboard/scripts/test_project_picker.py:L1-L46`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/scripts/test_project_picker.py#L1-L46) Check that folder validation avoids writes and rejects hidden or invalid paths.
- [`dashboard/server/authoringPlugin.ts:L5-L541`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/server/authoringPlugin.ts#L5-L541) Limit planning and creation to Default, and upgrades to the selected organization and team.
- [`dashboard/server/pickFolder.py:L1-L83`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/server/pickFolder.py#L1-L83) Browse one local directory level and check a proposed folder without creating it.
- [`dashboard/server/studioJobs.ts:L4`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/server/studioJobs.ts#L4) Use Studio's existing job handling for project plans.
- [`dashboard/src/components/CodexSetup.tsx:L19-L39`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/components/CodexSetup.tsx#L19-L39) Reuse the configured Codex connection and request handling for guided setup.
- [`dashboard/src/components/GuidedUpgrade.tsx:L1-L99`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/components/GuidedUpgrade.tsx#L1-L99) Show an eligible team's proposed changes and require confirmation of the reviewed version.
- [`dashboard/src/components/ProjectWizard.tsx:L1-L313`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/components/ProjectWizard.tsx#L1-L313) Review responsibilities, required policies, tags and channel directions before creating a project.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L299`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/components/TeamExplorer.tsx#L1-L299) Offer the wizard, upgrade control and communication view alongside session workflows.
- [`dashboard/src/lib/api.ts:L669-L685`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/lib/api.ts#L669-L685) Add scoped preview and confirmation requests.
- [`dashboard/src/lib/projectWizard.ts:L1-L50`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/lib/projectWizard.ts#L1-L50) Keep folder details local and check plans before review.
- [`dashboard/src/lib/studioCatalog.ts:L3-L6`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/lib/studioCatalog.ts#L3-L6) Default guided teams to the workflow map while preserving explicit view links.
- [`dashboard/src/lib/studioJobs.ts:L1`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/lib/studioJobs.ts#L1) Reconnect to in-progress plan generation without repeating the request.
- [`dashboard/src/lib/teamMap.ts:L21-L72`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/dashboard/src/lib/teamMap.ts#L21-L72) Recognize session and managed versions of the same guided workflow.
- [`docs/guided-projects.md:L1-L53`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/docs/guided-projects.md#L1-L53) Explain project creation, upgrades, permission limits and continued onboarding.
- [`packages/pipeline/src/pipeline/authoring.py:L606-L759`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/authoring.py#L606-L759) Share the authoring lock and rollback helper, and restrict guided changes to the host.
- [`packages/pipeline/src/pipeline/drafter.py:L38-L837`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/drafter.py#L38-L837) Send the redacted project description to the checked model and validate its response.
- [`packages/pipeline/src/pipeline/guided_setup.py:L1-L152`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/guided_setup.py#L1-L152) Stage tagged definitions, validate managed dispatch size and keep session onboarding as the default.
- [`packages/pipeline/src/pipeline/guided_upgrade.py:L1-L334`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/guided_upgrade.py#L1-L334) Bind review to the exact changes, protect active runs and publish team membership last.
- [`packages/pipeline/src/pipeline/orgs.py:L5-L316`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/orgs.py#L5-L316) Validate the staged guided organization before initializing its project directory.
- [`packages/pipeline/src/pipeline/team_directories.py:L187-L216`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/team_directories.py#L187-L216) Check for overlapping folder assignments and bind the original project team.
- [`packages/pipeline/src/pipeline/team_maps.py:L366-L403`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/team_maps.py#L366-L403) Show guided names and responsibilities in the team map.
- [`packages/pipeline/src/pipeline/team_setup.py:L11-L391`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/team_setup.py#L11-L391) Validate local setup requests and connect guided creation to onboarding and upgrade.
- [`packages/pipeline/src/pipeline/wizard_plan.py:L1-L172`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/wizard_plan.py#L1-L172) Require generated tags and explicit channel permissions while accepting older saved plans.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L9-L314`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/workflow_controller.py#L9-L314) Serialize named workflow startup with publication so a new run cannot pin partially updated definitions.
- [`packages/pipeline/src/pipeline/workflow_proposal.py:L98-L127`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/src/pipeline/workflow_proposal.py#L98-L127) Share managed workflow checks, message limits and default-deny permissions with Studio.
- [`packages/pipeline/tests/test_drafter.py:L117-L119`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/tests/test_drafter.py#L117-L119) Consume the test request before returning a redirect to avoid Windows socket resets.
- [`packages/pipeline/tests/test_guided_setup.py:L1-L233`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/tests/test_guided_setup.py#L1-L233) Exercise first-chat routing, tagged workflows, publication failures and dispatch limits.
- [`packages/pipeline/tests/test_guided_upgrade.py:L1-L289`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/tests/test_guided_upgrade.py#L1-L289) Exercise message exchange, stale previews, authorization, active runs and rollback.
- [`packages/pipeline/tests/test_wizard_plan.py:L1-L200`](https://github.com/Reality-Rode/core/blob/feat/guided-project-channels/packages/pipeline/tests/test_wizard_plan.py#L1-L200) Check references, generated metadata and Codex model binding on synthetic plans.

## Why

An ordered list of handoffs cannot express who may ask a question, reply or give feedback. Missing tags also make generated definitions harder to find. Guided setup now records both kinds of metadata and shows exactly which permissions it will install.

## Subsystem Impact

- Studio uses the existing Default Codex connection. Only the redacted description goes to the planner. Folder selection, project setup and upgrades stay local.
- The session workflow keeps its original ID and automatic directory routing. The managed companion uses explicit directional permissions, bounded messages and mandatory safeguards. The controller currently supports offline message peers. This change does not enable live execution or alter operator access.
- Existing teams keep their instructions and required policy links. Confirmation expires if the reviewed files or settings change. Upgrades protect in-flight managed runs and restore previous files on a failed write.
- The team map selects the communication view only for a verified guided pair. Explicit workflow and history links retain their selection.

## Verification

The Python commands use the workspace package source directories on `PYTHONPATH`.

- From `packages/pipeline`, `python -B -m pytest -q -p no:cacheprovider --tb=short tests/test_guided_setup.py tests/test_guided_upgrade.py tests/test_wizard_plan.py tests/test_workflow_proposal.py` passed all 72 cases in the initial focused run.
- From the repository root, `python -B -m pytest -q --tb=short -p no:cacheprovider packages/pipeline/tests/test_guided_upgrade.py::test_upgraded_channels_enforce_direction_and_replies` passed. The offline controller accepted a question, its matching reply and feedback. It refused a reverse question and an unsolicited answer.
- From the repository root, `python -B -m pytest -p no:cacheprovider -q packages/pipeline/tests/test_wizard_plan.py packages/pipeline/tests/test_drafter.py packages/pipeline/tests/test_shadow_interview.py --tb=short` passed 93 tests using synthetic provider responses.
- From `dashboard`, `npm test` passed 117 tests, `npm run build` completed and `python -B -m unittest scripts/test_project_picker.py` passed both folder checks.
- From each of `packages/knowledge`, `packages/runtime`, `packages/metrics`, `packages/closedloop` and `packages/harness`, `python -B -m pytest -q --tb=line -p no:cacheprovider` passed 193 tests in total. `python -B -m metrics.ci_gate` and `python -B -m harness.ci_gate` passed in their respective packages.
- From the repository root, `python -B -m pipeline.ci_gate` passed the policy and injection benchmark gates.

The initial parallel Windows run reported failures in starter onboarding and organization creation before two upstream integrations. That run was stopped when its base became stale. A focused run also reported one runtime setup failure during first-chat onboarding. The following isolated checks passed on the updated branch with the original assertions.

- From `packages/pipeline`, `python -B -m pytest -q -p no:cacheprovider --tb=short tests/test_guided_setup.py::test_guided_project_first_chat tests/test_guided_upgrade.py::test_upgrade_is_reviewed_preserves_project_and_is_repeat_safe tests/test_guided_upgrade.py::test_upgraded_channels_enforce_direction_and_replies tests/test_automatic_onboarding.py::test_distinct_live_clients_for_both_starters` passed all four cases.
- From `packages/pipeline`, `python -B -m pytest -q -p no:cacheprovider --tb=line tests/test_orgs_cli.py::test_create_isolated_org_and_list` passed.

GitHub Actions runs the full suite against the PR. Provider tests use fixtures. No live model request or managed rollout was needed.
