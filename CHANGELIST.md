# Changelist

## Summary

Deliver managed collaborative feature workflows with organization-scoped definitions, guarded assignments, patch artifacts and independent evidence gates, plus Studio configuration and monitoring.

## Changes

- [`.agents/skills/realityrode-workflow/SKILL.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/.agents/skills/realityrode-workflow/SKILL.md#L1) Adds the operator workflow and safety guidance for managed delivery.
- [`.gitignore:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/.gitignore#L1) Excludes local workflow state from the repository.
- [`AGENTS.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/AGENTS.md#L1) Adds repository-level agent workflow instructions.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/CHANGELIST.md#L1) Records branch changes, rationale, subsystem impact and verification for the PR.
- [`dashboard/scripts/workflow-smoke.mjs:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/scripts/workflow-smoke.mjs#L1) Adds browser-free HTTP smoke coverage for workflow setup and approval lifecycle.
- [`dashboard/server/authoringPlugin.ts:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/server/authoringPlugin.ts#L1) Adds server routes for workflow authoring, provider setup and managed run actions.
- [`dashboard/src/components/CodexSetup.tsx:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/src/components/CodexSetup.tsx#L1) Adds Codex availability and synthetic probe setup UI.
- [`dashboard/src/components/WorkflowSetup.tsx:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/src/components/WorkflowSetup.tsx#L1) Adds workflow definition, role, provider and gate configuration UI.
- [`dashboard/src/pages/Studio.tsx:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/src/pages/Studio.tsx#L1) Integrates provider setup into Studio so local readiness can be checked.
- [`dashboard/src/pages/Workflow.tsx:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/dashboard/src/pages/Workflow.tsx#L1) Adds managed workflow run and approval views.
- [`docs/plans/codex-isolation.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/docs/plans/codex-isolation.md#L1) Documents isolation checks and the passed synthetic `gpt-6-luna` echo on pinned Codex 0.179.0; no project data was sent.
- [`docs/plans/workflow-checks.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/docs/plans/workflow-checks.md#L1) Documents independent test, review and security evidence requirements.
- [`docs/plans/workflow-patch.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/docs/plans/workflow-patch.md#L1) Defines bounded patch artifacts and isolated application semantics.
- [`docs/plans/workflow-v2.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/docs/plans/workflow-v2.md#L1) Specifies workflow v2 interfaces, state transitions, collaboration, provider binding and persistence.
- [`docs/roadmap.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/docs/roadmap.md#L1) Adds durable managed workflows and verification to the roadmap.
- [`knowledge/workflows/feature-delivery-v2.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/knowledge/workflows/feature-delivery-v2.md#L1) Adds the staged collaborative feature-delivery procedure.
- [`knowledge/workflows/feature-delivery.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/knowledge/workflows/feature-delivery.md#L1) Keeps legacy workflow guidance aligned with the v2 delivery path.
- [`packages/knowledge/src/knowledge/schema.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/knowledge/src/knowledge/schema.py#L1) Supports workflow v2 records and their validation in the knowledge schema.
- [`packages/knowledge/tests/test_schema.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/knowledge/tests/test_schema.py#L1) Covers schema handling for workflow v2 definitions.
- [`packages/pipeline/src/pipeline/authoring.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/authoring.py#L1) Adds workflow authoring and validation services used by Studio.
- [`packages/pipeline/src/pipeline/codex_provider.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/codex_provider.py#L1) Implements isolated local Codex probing and managed provider execution.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/dashboard_export.py#L1) Exports workflow and provider state for dashboard display.
- [`packages/pipeline/src/pipeline/drafter.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/drafter.py#L1) Extends task drafting to carry workflow assignments and result contracts.
- [`packages/pipeline/src/pipeline/export_ui.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/export_ui.py#L1) Refreshes UI exports with managed workflow information.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/git_enforcement.py#L1) Enforces repository and assigned-path boundaries for workflow tasks.
- [`packages/pipeline/src/pipeline/injector.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/injector.py#L1) Carries workflow assignment context into injected instructions.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/role_injection_export.py#L1) Exports workflow roles and state for local telemetry.
- [`packages/pipeline/src/pipeline/session_hook.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/session_hook.py#L1) Integrates admitted sessions and recorded results with managed workflow state.
- [`packages/pipeline/src/pipeline/workflow_access.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_access.py#L1) Resolves organization and repository authority for workflow operations.
- [`packages/pipeline/src/pipeline/workflow_channels.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_channels.py#L1) Defines constrained participant communication channels.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_controller.py#L1) Coordinates assignment, submission, review, evidence, resume and completion transitions.
- [`packages/pipeline/src/pipeline/workflow_demo.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_demo.py#L1) Provides a deterministic demonstration of workflow operation.
- [`packages/pipeline/src/pipeline/workflow_engine.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_engine.py#L1) Implements workflow state, validation and transition rules.
- [`packages/pipeline/src/pipeline/workflow_guard.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_guard.py#L1) Guards assignments and transitions against scope, policy and evidence requirements.
- [`packages/pipeline/src/pipeline/workflow_spec.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_spec.py#L1) Defines typed workflow specifications and parsing/validation.
- [`packages/pipeline/src/pipeline/workflow_store.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_store.py#L1) Persists organization-scoped runs and append-only workflow events.
- [`packages/pipeline/src/pipeline/workflow_checks.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_checks.py#L1) Creates gate challenges and validates independent evidence attestations.
- [`packages/pipeline/src/pipeline/workflow_patch.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/src/pipeline/workflow_patch.py#L1) Validates and applies bounded patch artifacts in isolated candidate workspaces.
- [`packages/pipeline/tests/fixtures/workflow_v2/assignment.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/assignment.json#L1) Fixtures an immutable assignment example for contract tests.
- [`packages/pipeline/tests/fixtures/workflow_v2/collaborative.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/collaborative.json#L1) Fixtures permitted messages while preserving active-step ownership.
- [`packages/pipeline/tests/fixtures/workflow_v2/linear.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/linear.json#L1) Fixtures a linear handoff and rejection trace.
- [`packages/pipeline/tests/fixtures/workflow_v2/nested-rejection.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/nested-rejection.json#L1) Fixtures nested tester and implementation rework routing.
- [`packages/pipeline/tests/fixtures/workflow_v2/provider.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/provider.json#L1) Fixtures provider binding and probe states without credentials.
- [`packages/pipeline/tests/fixtures/workflow_v2/result.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/result.json#L1) Fixtures a typed result envelope with check evidence.
- [`packages/pipeline/tests/fixtures/workflow_v2/workflow.json:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/fixtures/workflow_v2/workflow.json#L1) Fixtures an organization-scoped multi-step workflow definition.
- [`packages/pipeline/tests/test_codex_provider.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_codex_provider.py#L1) Tests provider readiness, isolation, probe and result handling.
- [`packages/pipeline/tests/test_workflow_access.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_access.py#L1) Tests organization and repository access boundaries.
- [`packages/pipeline/tests/test_workflow_controller.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_controller.py#L1) Tests guarded controller transitions and evidence lifecycle.
- [`packages/pipeline/tests/test_workflow_engine.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_engine.py#L1) Tests workflow state machine behavior and refusal cases.
- [`packages/pipeline/tests/test_workflow_guard.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_guard.py#L1) Tests policy, patch and transition guard conditions.
- [`packages/pipeline/tests/test_workflow_provider_api.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_provider_api.py#L1) Tests provider integration through the workflow API.
- [`packages/pipeline/tests/test_workflow_spec.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_spec.py#L1) Tests definition parsing and validation.
- [`packages/pipeline/tests/test_workflow_trace.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_trace.py#L1) Tests trace provenance and transition history.
- [`packages/pipeline/tests/test_workflow_v2_e2e.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_v2_e2e.py#L1) Exercises end-to-end v2 workflow lifecycles.
- [`packages/pipeline/tests/test_workflow_checks.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_checks.py#L1) Tests challenge creation and evidence attestation validation.
- [`packages/pipeline/tests/test_workflow_patch.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/pipeline/tests/test_workflow_patch.py#L1) Tests patch parsing, safety checks and isolated application.
- [`packages/runtime/src/realityrode_runtime/mcp_client.py:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/packages/runtime/src/realityrode_runtime/mcp_client.py#L1) Adjusts runtime client integration for managed workflow dispatch.
- [`templates/base-software-dev/knowledge/workflows/feature-delivery-v2.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/templates/base-software-dev/knowledge/workflows/feature-delivery-v2.md#L1) Ships the v2 workflow with the base software development template.
- [`templates/base-software-dev/knowledge/workflows/feature-delivery.md:L1`](https://github.com/Reality-Rode/core/blob/feat/openai-collaborative-workflows/templates/base-software-dev/knowledge/workflows/feature-delivery.md#L1) Updates the template's legacy workflow pointer for compatibility.

## Why

Multi-step work needs explicit ownership, bounded authority and evidence tied to the exact candidate. The workflow engine makes handoffs and rework auditable, while isolated provider execution and independent checks prevent an agent's own report from serving as proof. Studio gives operators a local way to configure and inspect those controls.

## Subsystem Impact

Touches pipeline workflow state, provider dispatch, patch application, evidence checks, knowledge schema, runtime integration and the dashboard Studio. Workflow data stays organization scoped; external model execution requires the isolated provider path and synthetic probing. The dashboard smoke script exercises HTTP setup and approval lifecycle without browser automation.

## Verification

- `python -B -m pytest packages/pipeline/tests/test_codex_provider.py -q` — passed (50 tests).
- `python -B -m pytest packages/pipeline/tests/test_workflow_patch.py packages/pipeline/tests/test_workflow_guard.py -q` — passed (59 tests).
- `npm run build` (from `dashboard/`, Node 24) — passed.
- `node scripts/workflow-smoke.mjs` (from `dashboard/`) — passed HTTP setup and approval lifecycle without a browser.
- Synthetic `gpt-6-luna` echo on pinned Codex 0.179.0 — passed using synthetic input only; no project data was sent.
- `python -B -m pytest packages/pipeline/tests -q --tb=line` passed all 601 tests on Windows with 22 deprecation warnings.
- `python -B -m pytest -q --tb=line` passed in each of the runtime, knowledge, metrics, harness and closedloop packages.
- `python -B -m pipeline.ci_gate`, `python -B -m harness.ci_gate` and `python -B -m metrics.ci_gate` passed.

The live probe used synthetic text only. The end-to-end tests used disposable repositories and independent fixture evidence. Deployment requires local rollout, operator provisioning and trusted evidence sources. Broker changes remain in an isolated candidate workspace until separately promoted.
