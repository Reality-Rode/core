## Summary

Managed workflows now ask one small list which programs may run a live step. Codex is the only entry. Its behavior does not change.

## Changes

- [`packages/pipeline/src/pipeline/managed_providers.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/managed_providers.py) is new. It holds each program's exact terms (transport, sign-in, program and arguments), checks a request against them and opens the connection.
- [`workflow_engine.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_engine.py), [`workflow_controller.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_controller.py), [`workflow_references.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_references.py), [`workflow_review_events.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_review_events.py), [`workflow_guides.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_guides.py), [`role_injection_export.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/role_injection_export.py) and [`session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/session_hook.py) use that list instead of their own Codex checks.
- Role instructions for a step use the model hint of the step's own provider. For Codex and offline runs that is still OpenAI.
- [`workflow_guard.py`](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/packages/pipeline/src/pipeline/workflow_guard.py) protects the new file from patches made by workflow steps, like the other control files.

## Why

Step 1 of CC-14 in the [Claude Code plan](https://github.com/Reality-Rode/core/blob/feat/managed-provider-interface/docs/plans/claude-code-compatibility.md). The Codex checks were repeated in six places. A second provider would have needed changes in each.

## Subsystem Impact

Managed workflow dispatch. Stored runs keep the same format. No new provider can run.

## Verification

- The existing tests pass unchanged. Full pipeline suite on Windows: 2,588 passed, 3 skipped.
- New tests keep the exact format of stored Codex runs, refuse every changed term and refuse a mix of terms from different programs.
- An independent review compared 43,209 combinations of terms with the previous code. Results and errors were identical.
