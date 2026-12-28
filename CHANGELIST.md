## Summary

Create a blank organization or install Engineering or Game Dev Studio, select a team across the dashboard and assign local folders to that team. Draft with Agent now offers the models available to the signed-in Codex account.

## Changes

- [`.gitignore:L42`](https://github.com/Reality-Rode/core/blob/feat/team-setup/.gitignore#L42) — Keep local setup records and interrupted writes outside source control.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/team-setup/CHANGELIST.md#L1) — Record the implementation and verification for this review.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/package.json#L8) — Include team setup and Studio scoping tests in the dashboard suite.
- [`dashboard/scripts/studio-scope.test.mjs:L1-L39`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/scripts/studio-scope.test.mjs#L1-L39) — Ensure scoped drafts use only visible definitions.
- [`dashboard/scripts/team-setup.test.mjs:L1-L43`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/scripts/team-setup.test.mjs#L1-L43) — Check team setup options and workflow-derived role and policy counts.
- [`dashboard/scripts/teamMap.test.mjs:L3-L118`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/scripts/teamMap.test.mjs#L3-L118) — Exercise role policies, version selection, team membership and independent run histories.
- [`dashboard/scripts/workflow-smoke.mjs:L72-L468`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/scripts/workflow-smoke.mjs#L72-L468) — Exercise account discovery, provider selection, proposal previews and organization switching in Chromium.
- [`dashboard/server/authoringPlugin.ts:L143-L482`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/server/authoringPlugin.ts#L143-L482) — Forward bounded desktop setup requests through organization and authorization checks.
- [`dashboard/server/liveDataPlugin.ts:L264-L275`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/server/liveDataPlugin.ts#L264-L275) — Refresh local team data in live dashboard snapshots.
- [`dashboard/src/components/CodexSetup.tsx:L60-L274`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/CodexSetup.tsx#L60-L274) — Share provider state and offer only available models in the connection and draft controls.
- [`dashboard/src/components/TeamDirectories.tsx:L1-L150`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/TeamDirectories.tsx#L1-L150) — Edit multiple folders with stale-write handling and explicit removal.
- [`dashboard/src/components/TeamExplorer.tsx:L1-L263`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/TeamExplorer.tsx#L1-L263) — Separate installed teams from starter previews, guide first setup and expose directory settings.
- [`dashboard/src/components/TeamLibrary.tsx:L1-L74`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/TeamLibrary.tsx#L1-L74) — Show scoped role, policy and workflow catalogs for teams and previews.
- [`dashboard/src/components/TeamSetup.tsx:L1-L169`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/TeamSetup.tsx#L1-L169) — Offer blank setup, starter installation and team creation with visible membership.
- [`dashboard/src/components/WorkflowSetup.tsx:L241-L418`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/WorkflowSetup.tsx#L241-L418) — Constrain the run planner to the selected team's workflows.
- [`dashboard/src/components/shell.tsx:L9-L213`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/components/shell.tsx#L9-L213) — Keep the selected organization and team visible during navigation.
- [`dashboard/src/lib/api.ts:L193-L724`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/lib/api.ts#L193-L724) — Type organization setup, private team settings, team-tagged sessions and draft model requests.
- [`dashboard/src/lib/studioScope.ts:L1-L35`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/lib/studioScope.ts#L1-L35) — Generate draft defaults from the selected catalog.
- [`dashboard/src/lib/teamMap.ts:L49-L139`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/lib/teamMap.ts#L49-L139) — Resolve scoped definitions and apply delivery version and run ownership rules.
- [`dashboard/src/lib/teamScope.ts:L1-L22`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/lib/teamScope.ts#L1-L22) — Share the current team and refreshed snapshot across dashboard views.
- [`dashboard/src/lib/teamSetup.ts:L1-L53`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/lib/teamSetup.ts#L1-L53) — Centralize available starters, ID suggestions and workflow selection.
- [`dashboard/src/pages/Settings.tsx:L5-L50`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/pages/Settings.tsx#L5-L50) — Expose desktop team directory preferences.
- [`dashboard/src/pages/Studio.tsx:L15-L1150`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/pages/Studio.tsx#L15-L1150) — Use team-specific definitions, refresh approved changes and bind Codex drafts to the selected model.
- [`dashboard/src/pages/Workflow.tsx:L6-L340`](https://github.com/Reality-Rode/core/blob/feat/team-setup/dashboard/src/pages/Workflow.tsx#L6-L340) — Filter run history by recorded team and preserve historical links.
- [`docs/ui-spec.md:L12-L90`](https://github.com/Reality-Rode/core/blob/feat/team-setup/docs/ui-spec.md#L12-L90) — Document empty setup, starter previews, working directory routing and model selection.
- [`packages/knowledge/src/knowledge/org_schema.py:L89-L142`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/knowledge/src/knowledge/org_schema.py#L89-L142) — Allow an explicitly empty workflow default and derived team membership.
- [`packages/pipeline/src/pipeline/authoring.py:L22-L969`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/authoring.py#L22-L969) — Activate new roles in scratch organizations on approval and serialize local authoring changes.
- [`packages/pipeline/src/pipeline/codex_provider.py:L25-L823`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/codex_provider.py#L25-L823) — Discover available models from the signed-in provider and reset verification when the model changes.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L444-L445`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/dashboard_export.py#L444-L445) — Retain safe team IDs in exported session history.
- [`packages/pipeline/src/pipeline/drafter.py:L32-L708`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/drafter.py#L32-L708) — Reject stale model choices and expose provider results in the local worker.
- [`packages/pipeline/src/pipeline/export_ui.py:L545-L603`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/export_ui.py#L545-L603) — Include installed team membership and default workflow metadata in dashboard snapshots.
- [`packages/pipeline/src/pipeline/injector.py:L790-L891`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/injector.py#L790-L891) — Constrain knowledge selection to permitted role dependencies, policies and required organization rules.
- [`packages/pipeline/src/pipeline/orgs.py:L8-L373`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/orgs.py#L8-L373) — Create local empty and starter organizations with safe paths and atomic setup.
- [`packages/pipeline/src/pipeline/session_hook.py:L11-L2659`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/session_hook.py#L11-L2659) — Route admissions and follow-up commands by directory, validating role packs and retaining Git checks.
- [`packages/pipeline/src/pipeline/team_directories.py:L1-L227`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/team_directories.py#L1-L227) — Store private per-checkout assignments and resolve the closest matching local folder.
- [`packages/pipeline/src/pipeline/team_maps.py:L18-L356`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/team_maps.py#L18-L356) — Validate local team data and derive membership from current workflows.
- [`packages/pipeline/src/pipeline/team_setup.py:L1-L197`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/src/pipeline/team_setup.py#L1-L197) — Validate local organization and team requests before writing any setup data.
- [`packages/pipeline/tests/test_authoring.py:L6-L555`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_authoring.py#L6-L555) — Verify promotion, role activation and rollback for empty organizations.
- [`packages/pipeline/tests/test_codex_provider.py:L156-L215`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_codex_provider.py#L156-L215) — Test provider catalog validation, model changes and probe behavior.
- [`packages/pipeline/tests/test_shadow_interview.py:L59-L67`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_shadow_interview.py#L59-L67) — Exercise model configuration in the onboarding fixture.
- [`packages/pipeline/tests/test_team_admission.py:L1-L219`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_team_admission.py#L1-L219) — Cover routed sessions, stale policies, managed workflow boundaries and Git protections.
- [`packages/pipeline/tests/test_team_directories.py:L1-L131`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_team_directories.py#L1-L131) — Check path isolation, stale settings, nested matching and exported team identity.
- [`packages/pipeline/tests/test_team_setup.py:L1-L279`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_team_setup.py#L1-L279) — Cover local setup, blank organizations, starter installation and membership updates.
- [`packages/pipeline/tests/test_workflow_provider_api.py:L9-L176`](https://github.com/Reality-Rode/core/blob/feat/team-setup/packages/pipeline/tests/test_workflow_provider_api.py#L9-L176) — Check model selection and draft consistency over the provider API.

## Why

The previous dashboard mixed starter examples with installed definitions. People need to see which roles and rules apply to the current team, choose a workspace for new chats and select an available model without looking up its ID.

## Subsystem Impact

- Dashboard setup and Studio use the selected team's workflows, participants and policies. Existing unassigned run history stays under All teams.
- The session hook reads private per-checkout assignments. A more specific directory wins. Stale role packs require re-admission. Managed execution keeps its own authorization. Game projects still need an initial Git commit.
- Engineering previews managed V2. Installed organizations see one delivery choice based on their configured default. Existing workflow IDs and run links remain valid.
- Codex model changes require a new probe. Choices are scoped to the organization and dashboard worker. Blank organizations install no definitions. Routed sessions still require the two shared safety policies.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_maps.py packages/pipeline/tests/test_team_setup.py packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_team_directories.py packages/pipeline/tests/test_dashboard_v2_export.py packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_codex_provider.py packages/pipeline/tests/test_shadow_interview.py packages/pipeline/tests/test_workflow_provider_api.py packages/pipeline/tests/test_session_hook.py --tb=short` passed 187 tests.
- From `dashboard`, `npm test` passed 72 tests and `npm run build` passed with the existing bundle size warning.
- From `dashboard`, `node scripts/workflow-smoke.mjs --browser` passed model selection, draft generation, review, approval, workflow start and organization isolation using a synthetic account and Chromium.
- A disposable dashboard and Git project verified zero definitions in a blank organization, seven installed game roles, saving two directories and admitting a Gameplay Engineer session in a nested folder. Clearing the assignments also passed.
- `git diff --check` passed.
