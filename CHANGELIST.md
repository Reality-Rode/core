# Changelist

## Summary

Limit staged project text to the exact approved offline assignment, recheck permissions at delivery and prevent local SDK traces from reaching other registered project files. This is the supervised isolation step following #23.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1995-L2007`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/src/pipeline/session_hook.py#L1995-L2007) Enable private responses only for operator CLI dispatch and retry.
- [`.github/workflows/ci.yml:L8-L11`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/.github/workflows/ci.yml#L8-L11) Run the existing PR checks when a change targets a feature branch in a stack.
- [`packages/pipeline/src/pipeline/workflow_access.py:L174-L236`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/src/pipeline/workflow_access.py#L174-L236) Load grants from the operator profile, protect harness control paths and bind storage to the organization and target repository.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L498-L587`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/src/pipeline/workflow_controller.py#L498-L587) Pin grants to the run and recheck authorization after claiming an initial dispatch or retry. Block live transport for runs with project inputs.
- [`packages/pipeline/src/pipeline/workflow_inputs.py:L31-L177`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/src/pipeline/workflow_inputs.py#L31-L177) Validate exact assignment identity, size, expiry, portable names and the contents of a private, unlinked file.
- [`packages/pipeline/tests/test_dispatch_boundaries.py:L51-L287`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/tests/test_dispatch_boundaries.py#L51-L287) Test identical paths across repositories and organizations, private CLI and Studio, recovered dispatches, role denials and revocation with test transports.
- [`packages/pipeline/tests/test_workflow_inputs.py:L1-L159`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/pipeline/tests/test_workflow_inputs.py#L1-L159) Exercise malformed grants, stale snapshots, tampering, file links, expiry and byte limits.
- [`packages/runtime/src/realityrode_runtime/tracing.py:L90-L198`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/runtime/src/realityrode_runtime/tracing.py#L90-L198) Require a matching active trace for registered sinks and reject linked destinations.
- [`packages/runtime/src/realityrode_runtime/hello.py:L23-L79`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/runtime/src/realityrode_runtime/hello.py#L23-L79) Bind the stub and live example to explicit local trace scopes.
- [`packages/runtime/tests/test_trace_isolation.py:L1-L248`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/packages/runtime/tests/test_trace_isolation.py#L1-L248) Cover duplicate trace IDs, explicit foreign parents, threads, nested scopes, task inheritance and linked destinations.
- [`docs/plans/workflow-v2.md:L85-L117`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/docs/plans/workflow-v2.md#L85-L117) Explain provisioning, the mock-only delivery contract and how to reproduce the checks.
- [`docs/plans/organization-runtime.md:L45-L51`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/docs/plans/organization-runtime.md#L45-L51) Document what shared-process trace routing and managed grants protect.
- [`docs/roadmap.md:L30-L33`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/docs/roadmap.md#L30-L33) Record supervised progress and the remaining deployment controls.
- [`CHANGELIST.md:L1-L7`](https://github.com/Reality-Rode/core/blob/feat/project-boundaries/CHANGELIST.md#L1-L7) Capture the scope and test results for this revision.

## Why

A queued delivery can outlive operator approval. Separate local trace destinations also received each other’s events in a shared process. These changes test both boundaries using synthetic markers and temporary operator profiles.

## Subsystem Impact

The managed controller binds the policy to the run. Changes to the protected path policy can require a fresh managed run. Input grants are optional and unavailable to Studio and live providers. Worker OS isolation, credential mediation, secure evidence writers and network enforcement remain future work. Existing external SDK exporters are unchanged.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_dispatch_boundaries.py packages/pipeline/tests/test_workflow_inputs.py packages/runtime/tests/test_trace_isolation.py` passed 71 boundary checks.
- `python -B -m pytest -q packages/runtime/tests` passed 19 tests, including shared-process routing and link checks.
- `python -B -m harness.ci_gate`, `python -B -m metrics.ci_gate` and `python -B -m pipeline.ci_gate` passed. Tier 2 scored 25/26, Tier 3 scored 20/20 and the holdout scored 18/19.
- `python -B -m pipeline.export_ui --org default --repo . --out results/export-check` preserved all four passing outcome controls.
