## Summary

Owners can edit suggested chat policy titles, descriptions and tags, stage bulk metadata edits, and approve revisions to an existing rule. Studio shows which roles require a policy and offers to share an exact match across roles. Approval verifies delivery to each assigned role and rolls back the change if verification fails.

Existing policy IDs and approval records stay in place. This change leaves existing duplicate definitions separate.

## Changes

- [`CHANGELIST.md:L1-L7`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/CHANGELIST.md#L1-L7) Document the rollout precautions and test results for reviewers.
- [`README.md:L14`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/README.md#L14) Link the owner guide from the main project documentation.
- [`dashboard/scripts/onboarding-server.test.mjs:L81-L150`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/scripts/onboarding-server.test.mjs#L81-L150) Check local access, request limits and routing for owner actions.
- [`dashboard/scripts/teamMap.test.mjs:L101-L115`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/scripts/teamMap.test.mjs#L101-L115) Test direct assignments, workflow requirements and preservation of legacy tags.
- [`dashboard/server/authoringPlugin.ts:L532-L557`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/server/authoringPlugin.ts#L532-L557) Route approval and metadata requests through the authenticated local desktop.
- [`dashboard/src/components/PolicyAssignments.tsx:L1-L15`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/components/PolicyAssignments.tsx#L1-L15) Distinguish direct assignments from workflow steps and flag unattached policies.
- [`dashboard/src/components/PolicyMetadataEditor.tsx:L1-L107`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/components/PolicyMetadataEditor.tsx#L1-L107) Let owners edit suggested fields or stage changes to as many as 25 policies.
- [`dashboard/src/components/TeamLibrary.tsx:L61-L64`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/components/TeamLibrary.tsx#L61-L64) Show titles, descriptions, tags and assigned roles on policy cards.
- [`dashboard/src/lib/api.ts:L791-L814`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/lib/api.ts#L791-L814) Send owner decisions with the reviewed proposal revision.
- [`dashboard/src/lib/policyMetadata.ts:L1-L30`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/lib/policyMetadata.ts#L1-L30) Send only edited fields so a title change preserves existing tags.
- [`dashboard/src/lib/teamMap.ts:L31-L41`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/lib/teamMap.ts#L31-L41) Separate active workflow requirements from direct role assignments.
- [`dashboard/src/pages/Knowledge.tsx:L22-L23`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/pages/Knowledge.tsx#L22-L23) Make policy titles and role assignments visible in the knowledge catalog.
- [`dashboard/src/pages/Studio.tsx:L770-L818`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/dashboard/src/pages/Studio.tsx#L770-L818) Combine owner review and role selection with the active run checks that guard promotion.
- [`docs/policy-review.md:L1-L44`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/docs/policy-review.md#L1-L44) Explain policy submission, approval, assignment and upgrade precautions.
- [`evals/role_feedback/cases.json:L1-L86`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/evals/role_feedback/cases.json#L1-L86) Provide synthetic chat scenarios for repeatable feedback evaluations.
- [`packages/knowledge/src/knowledge/schema.py:L74-L76`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/knowledge/src/knowledge/schema.py#L74-L76) Represent titles, descriptions and optional injection tags in knowledge documents.
- [`packages/knowledge/src/knowledge/store.py:L65-L66`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/knowledge/src/knowledge/store.py#L65-L66) Include titles and descriptions in text search.
- [`packages/pipeline/src/pipeline/authoring.py:L570-L618`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/authoring.py#L570-L618) Check active runs under the shared publication lock, validate live revisions and roll back failed writes.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L469-L472`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/dashboard_export.py#L469-L472) Include organization management sessions in dashboard workflow reporting.
- [`packages/pipeline/src/pipeline/export_ui.py:L250-L253`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/export_ui.py#L250-L253) Expose feedback replay results in the dashboard evaluation export.
- [`packages/pipeline/src/pipeline/feedback_controls.py:L1-L136`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/feedback_controls.py#L1-L136) Replay synthetic feedback requests and report actual outcomes.
- [`packages/pipeline/src/pipeline/feedback_review.py:L1-L376`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/feedback_review.py#L1-L376) Bind owner approval to a reviewed draft and offer reuse when a team already has the same rule.
- [`packages/pipeline/src/pipeline/guided_setup.py:L102`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/guided_setup.py#L102) Default new guided policies to explicit assignment.
- [`packages/pipeline/src/pipeline/guided_upgrade.py:L192-L197`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/guided_upgrade.py#L192-L197) Preserve optional eligibility while filling missing catalog metadata during upgrades.
- [`packages/pipeline/src/pipeline/injector.py:L240-L265`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/injector.py#L240-L265) Separate optional selection from descriptive tags and keep display fields out of policy prompts.
- [`packages/pipeline/src/pipeline/live_catalog.py:L69-L71`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/live_catalog.py#L69-L71) Expose policy titles and descriptions to catalog readers.
- [`packages/pipeline/src/pipeline/manager_session.py:L1-L106`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/manager_session.py#L1-L106) Recognize explicit organization management requests and enforce the assigned directory.
- [`packages/pipeline/src/pipeline/organization_manager.py:L1-L403`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/organization_manager.py#L1-L403) Let managers propose scoped policy edits and role attachments for owner approval.
- [`packages/pipeline/src/pipeline/organization_pack.py:L243-L245`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/organization_pack.py#L243-L245) Use effective injection settings when resolving portable policy dependencies.
- [`packages/pipeline/src/pipeline/policy_injection.py:L1-L81`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/policy_injection.py#L1-L81) Check required policy delivery against managed workflow restrictions and the dispatch size limit.
- [`packages/pipeline/src/pipeline/policy_metadata.py:L1-L138`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/policy_metadata.py#L1-L138) Validate metadata and stage individually reviewable bulk changes.
- [`packages/pipeline/src/pipeline/policy_promotion.py:L1-L150`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/policy_promotion.py#L1-L150) Verify approved chat IDs, bind affected roles and preserve unchanged instruction bytes.
- [`packages/pipeline/src/pipeline/role_feedback.py:L1-L185`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/role_feedback.py#L1-L185) Capture role feedback with optional metadata and detect duplicate submissions.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L15`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/role_injection_export.py#L15) Evaluate required and optional policy coverage using the same eligibility rules as runtime.
- [`packages/pipeline/src/pipeline/session_hook.py:L2869-L3016`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/session_hook.py#L2869-L3016) Expose feedback and organization editing commands and compare consistent policy snapshots.
- [`packages/pipeline/src/pipeline/team_maps.py:L371-L381`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/team_maps.py#L371-L381) Supply descriptive fields for active policies in team views.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L39`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/workflow_controller.py#L39) Share the dispatch action list with approval checks so both use the same permission budget.
- [`packages/pipeline/tests/test_feedback_review.py:L1-L414`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_feedback_review.py#L1-L414) Exercise approval history, conflicting edits, sharing, rollback and injection limits.
- [`packages/pipeline/tests/test_guided_upgrade.py:L290-L300`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_guided_upgrade.py#L290-L300) Check that catalog tags cannot grant optional guidance during an upgrade.
- [`packages/pipeline/tests/test_injector.py:L637-L663`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_injector.py#L637-L663) Verify that descriptive edits preserve prompt text and optional ordering.
- [`packages/pipeline/tests/test_manager_session.py:L1-L238`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_manager_session.py#L1-L238) Test manager routing, project scope and the proposal lifecycle from chat.
- [`packages/pipeline/tests/test_organization_manager.py:L1-L550`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_organization_manager.py#L1-L550) Cover attachment review, protected policies, stale revisions and organization exclusions.
- [`packages/pipeline/tests/test_role_feedback.py:L1-L140`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_role_feedback.py#L1-L140) Test role selection, input validation and feedback request handling.
- [`packages/pipeline/tests/test_session_feedback.py:L1-L170`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/tests/test_session_feedback.py#L1-L170) Verify feedback admission, scope and session behavior.

- [`packages/pipeline/src/pipeline/startup_cost.py:L19-L29`](https://github.com/Reality-Rode/core/blob/fix/feedback-policy-lifecycle-c81f/packages/pipeline/src/pipeline/startup_cost.py#L19-L29) Accept policy metadata in any field order while preserving the omitted-notes appendix for startup measurement.

## Why

Chat rules were hard to find, and adding a heading to the instruction could break duplicate detection. The reserved ID check also blocked revisions to approved rules. Keeping display metadata separate from instructions and optional selection lets owners improve catalog entries without changing the guidance agents receive.

## Subsystem Impact

- **Studio and Organization Manager** stage edits for local owner review. A changed proposal or affected role requires a fresh review. The desktop trusts the local host operator.
- **Policy injection** uses explicit assignments and a separate `injection_tags` field for optional guidance. Existing non-chat policies retain their previous optional eligibility. New policies default to an empty list.
- **Managed workflows** check the exact knowledge snapshot at dispatch. Finish active managed runs before installing this change because the runtime prompt format omits descriptive policy fields.

## Verification

- In `packages/pipeline`, `python -B -m pytest -q -p no:cacheprovider --tb=line --durations=10` reported 1,792 passed, one skipped and four failures while implementation was still underway.
- In the same directory, `python -B -m pytest -p no:cacheprovider -vv --tb=short tests/test_manager_session.py::test_project_chat_previews_stages_and_checks_an_actual_proposal tests/test_workflow_v2_e2e.py` passed all six tests on the finished code, including all four earlier failures.
- In the same directory, `python -B -m pytest -vv -p no:cacheprovider tests/test_feedback_review.py tests/test_injector.py tests/test_organization_manager.py tests/test_manager_session.py tests/test_workflow_controller.py --tb=short --maxfail=4` passed all 93 tests.
- In `dashboard`, `npm test` passed all 167 tests. `npm run build` and `npm run smoke` passed under Node 24.
- At the repository root, `python -B -m unittest discover -s scripts -p 'test_publication_guard.py'` passed all eight tests. `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
- After integrating #66, `python -B -m pytest -p no:cacheprovider -q tests/test_run_management.py tests/test_run_restart.py tests/test_feedback_review.py tests/test_organization_manager.py tests/test_workflow_controller.py tests/test_manager_session.py tests/test_authoring.py tests/test_organization_pack.py --tb=short` in `packages/pipeline` passed all 127 tests. In `dashboard`, `npm test` passed all 173 tests and `npm run build` succeeded.
- A local integration check in an isolated copy confirmed that an affected paused run blocked approval. Once the run ended, metadata changes passed approval without changing role prompts, rule bodies, previous approvals or evaluation files.
- After integrating the dashboard changes from #67, `npm test` passed all 176 dashboard tests and `npm run build` succeeded.

- After integrating current main, both startup receipt and session feedback suites passed (25 tests).
