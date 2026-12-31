## Summary

A managed workflow step can run in the Claude Code program installed on your computer, with your own sign-in. It is off until the operator turns it on.

This includes step 1 ([pull request 155](https://github.com/Reality-Rode/core/pull/155)), which must merge first.

## Changes

- [`claude_provider.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/claude_provider.py) is new. Each step opens a fresh session in an empty folder with everything optional off. It asks the session for its version, account, instructions, servers and settings, and sends text only if nothing extra is loaded. It accepts version 2.1.358 only.
- [`managed_providers.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/managed_providers.py) lists Claude with its exact terms.
- [`workflow_access.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/workflow_access.py) refuses Claude at every delivery unless the operator's private access file names it. [`workflow_controller.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/workflow_controller.py) refuses it where no operator check exists.
- [`session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/session_hook.py) accepts `--provider claude-local`.
- [`workflow_guard.py`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/packages/pipeline/src/pipeline/workflow_guard.py) protects the new files from patches made by workflow steps.
- [`Workflow.tsx`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/dashboard/src/pages/Workflow.tsx) names the new method in run history.
- [`managed-claude.md`](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/docs/managed-claude.md) explains how to turn it on, what each refusal means and the limits.

## Why

CC-14 in the [Claude Code plan](https://github.com/Reality-Rode/core/blob/feat/claude-managed-provider/docs/plans/claude-code-compatibility.md), using the option the owner chose after the isolation study (pull request 151).

## Subsystem Impact

Managed workflows. Codex and offline runs behave as before. The engine still applies patches, and the host still makes its own checks. Claude cannot write files or pass its own review.

## Verification

- 25 tests run the real program offline against a stand-in for the model service. A whole workflow completes with a rejection and a restart before every step. Others cover a retry, a cancelled run, a false claim of success, another tool call, a changed account and loaded instructions.
- An independent review found six defects, three of them serious. All are fixed. Tests cover the proven ones, except cleanup after a forced stop, where the instructions file is now deleted before the text is sent.
- Full pipeline suite on Windows, before merging the latest main: 2,603 passed, 3 skipped.
- With the owner's approval, one small synthetic workflow completed on Windows with a real subscription, including a rejection. The first try stopped safely when Claude reused an artifact ID, because the made-up role text did not ask for a new one.
- Not tested: macOS and company-managed settings on Windows.
