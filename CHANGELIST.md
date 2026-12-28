## Summary

Studio now starts draft, refinement and Shadowing requests in the background. The active form shows progress while Studio checks for a result. Promoting a new role also makes it available to workflow steps in organizations created from a starter. Owners can add a workflow to a team during promotion or later from its promoted proposal.

## Changes

- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/CHANGELIST.md#L1) — Record scope, operational limits and verification for this review.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/package.json#L8) — Include job lifecycle checks in the standard dashboard test run.
- [`dashboard/scripts/studio-jobs.test.mjs:L1-L123`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/scripts/studio-jobs.test.mjs#L1-L123) — Exercise duplicate, lost response, interruption, expiry, isolation and failure handling without a provider.
- [`dashboard/scripts/studio-scope.test.mjs:L3-L44`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/scripts/studio-scope.test.mjs#L3-L44) — Check that roles assigned to another team stay out of the unassigned list.
- [`dashboard/scripts/workflow-smoke.mjs:L3-L535`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/scripts/workflow-smoke.mjs#L3-L535) — Test authenticated polling, disabled controls, reload during generation, Shadowing, role selection and promotion to a team in an isolated dashboard.
- [`dashboard/server/authoringPlugin.ts:L1-L486`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/server/authoringPlugin.ts#L1-L486) — Route job submissions and status requests through the existing local authorization and organization checks. Allow time for the provider to finish.
- [`dashboard/server/studioJobs.ts:L1-L42`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/server/studioJobs.ts#L1-L42) — Keep one active job and bounded, short-lived replies in memory. Bind each ticket to the organization, command and submitted data.
- [`dashboard/src/components/CodexSetup.tsx:L1-L146`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/components/CodexSetup.tsx#L1-L146) — Send scenario preparation through the background transport while preserving provider setup behavior.
- [`dashboard/src/components/ShadowInterview.tsx:L137-L273`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/components/ShadowInterview.tsx#L137-L273) — Disable the active form, explain how to reconnect and distinguish invalid results from lost connections.
- [`dashboard/src/lib/api.ts:L1-L768`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/lib/api.ts#L1-L768) — Share job submission and draft recovery, and bind workflow assignment to the organization selected at approval.
- [`dashboard/src/lib/studioJobs.ts:L1-L109`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/lib/studioJobs.ts#L1-L109) — Remember an opaque ID and input digest in the tab, poll with backoff and stop listening on navigation.
- [`dashboard/src/lib/studioScope.ts:L11-L17`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/lib/studioScope.ts#L11-L17) — Identify active roles still available for assignment without including other teams’ members.
- [`dashboard/src/pages/Studio.tsx:L16-L1658`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/src/pages/Studio.tsx#L16-L1658) — Show generation progress, protect edits and restore interrupted drafts. List unassigned roles and support explicit team assignment during or after promotion.
- [`dashboard/tsconfig.json:L12`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/dashboard/tsconfig.json#L12) — Allow explicit TypeScript extensions used by the Node test runner.
- [`packages/pipeline/src/pipeline/authoring.py:L632`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/authoring.py#L632) — Activate newly promoted roles in active organizations including starter copies, while retaining exclusions and edit safeguards.
- [`packages/pipeline/src/pipeline/drafter.py:L566-L781`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/drafter.py#L566-L781) — Give managed generations a five-minute limit and preserve a verified connection when a parsed scenario batch fails local validation.
- [`packages/pipeline/src/pipeline/export_ui.py:L604-L611`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/export_ui.py#L604-L611) — Identify writable local teams that follow workflow membership so the selector omits fixed and manifest-managed rosters.
- [`packages/pipeline/src/pipeline/shadow_interview.py:L78-L94`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/shadow_interview.py#L78-L94) — Communicate the existing validation rules to the scenario generator.
- [`packages/pipeline/src/pipeline/team_setup.py:L6-L247`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/team_setup.py#L6-L247) — Attach an existing valid workflow to one local team under a lock, preserving prior memberships and the default workflow.
- [`packages/pipeline/src/pipeline/workflow_draft.py:L107-L282`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/src/pipeline/workflow_draft.py#L107-L282) — Limit visual step choices for workflows already attached to fixed rosters. Teams derived from workflow steps can still select newly promoted roles.
- [`packages/pipeline/tests/test_authoring.py:L25-L584`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/tests/test_authoring.py#L25-L584) — Verify starter role activation, workflow preview, unchanged team assignments and guards on disabled roles.
- [`packages/pipeline/tests/test_shadow_interview.py:L77-L165`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/tests/test_shadow_interview.py#L77-L165) — Verify a rejected scenario batch stays private and allows a manual retry with the same verified connection.
- [`packages/pipeline/tests/test_team_map_export.py:L122-L130`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/tests/test_team_map_export.py#L122-L130) — Verify that assignment options only include team IDs allowed through the existing redaction filter.
- [`packages/pipeline/tests/test_team_setup.py:L14-L397`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/tests/test_team_setup.py#L14-L397) — Cover repeat requests, concurrent additions, invalid workflows, organization boundaries and team restrictions.
- [`packages/pipeline/tests/test_workflow_provider_api.py:L66-L173`](https://github.com/Reality-Rode/core/blob/fix/studio-background-jobs/packages/pipeline/tests/test_workflow_provider_api.py#L66-L173) — Check the generation time budget separately from the connection probe.

## Why

A long generation could outlast the request or the managed provider deadline. A rejected scenario batch could also invalidate the connection and make a manual retry fail. Separately, the promotion path wrote new roles to disk but only activated them in blank organizations. Approved workflows could also be missing from the team view because promotion did not assign a team.

## Subsystem Impact

The existing local authoring checks protect both submission and status. Older synchronous callers still work. Managed generation gets five minutes and the server watchdog allows thirty more seconds. The worker accepts one generation at a time. Results stay in memory for ten minutes after completion and disappear on server restart. Polling never repeats a generation.

A tab keeps an opaque ticket and input digest. Drafts reconnect in the same organization and team after reload. Reopening Shadowing and submitting the same example for the same draft and provider reconnects to its request. No recovery stages a proposal automatically. Rejected scenario content stays private and validation remains mandatory.

New roles are activated only for the owning organization. Team views list unassigned roles separately. Existing disabled or excluded roles and other teams retain their settings. A workflow can be linked to a local team whose membership follows workflow steps. The promotion button shows the destination team. Assignment checks the live workflow and can be retried independently. It does not change defaults or grant permission to run anything. There is no bulk migration of existing roles or workflows.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_workflow_draft.py packages/pipeline/tests/test_workflow_provider_api.py packages/pipeline/tests/test_shadow_interview.py packages/pipeline/tests/test_shadow_scenarios.py packages/pipeline/tests/test_codex_provider.py packages/pipeline/tests/test_workflow_proposal.py packages/pipeline/tests/test_drafter.py packages/pipeline/tests/test_team_setup.py packages/pipeline/tests/test_team_map_export.py packages/pipeline/tests/test_team_directories.py --tb=short` passed 239 tests.
- `python -B -m pytest -q packages/pipeline/tests/test_team_setup.py packages/pipeline/tests/test_team_map_export.py --tb=short` passed 27 tests after the export eligibility and publication filters were aligned.
- `pytest -q -p no:cacheprovider --tb=line packages/pipeline/tests` passed 1,221 tests on the initial generation and promotion changes. The team assignment feature was added during this run and verified separately.
- In `dashboard`, `npm test` passed 80 tests and `npm run build` succeeded with the existing bundle-size warning.
- In `dashboard`, `node scripts/workflow-smoke.mjs --browser` passed HTTP and Chromium checks using an isolated checkout and synthetic providers. No live model request was made.
- `git diff --check` passed.
