## Summary

Codex now refuses edits that a session's role does not allow, before they happen. Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-edit-checks/packages/pipeline/src/pipeline/codex_hook.py#L1) checks each call with the same limits as Claude Code. It reads every file in a patch.
- [`packages/pipeline/src/pipeline/claude_hook.py:L449`](https://github.com/Reality-Rode/core/blob/feat/codex-edit-checks/packages/pipeline/src/pipeline/claude_hook.py#L449) lets an adapter name its own harmless tools, find a call's files and decide how to ask. Claude Code behaves as before.
- [`integrations/codex/realityrode.py:L17`](https://github.com/Reality-Rode/core/blob/feat/codex-edit-checks/integrations/codex/realityrode.py#L17) refuses the call if RealityRode itself fails to start.
- [`docs/codex.md:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-edit-checks/docs/codex.md#L1) and [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-edit-checks/docs/provider-parity.md#L1) are updated.

## Why

A reviewer's edit in Codex went through and was reported only when the task was recorded.

## Subsystem Impact

- **New behavior:** Codex cannot ask the user from a hook, and runs the call if a hook tries. So a reviewer or tester is refused commands that could change something, including tests. The user allows one by replying `allow <code>`. For a tool from an MCP server, that covers every call to the tool.
- **Limit:** Codex runs the call if the hook takes over a minute or its Python program is gone. The Git check still reports the change.
- **Limit:** with assigned paths, only patches are stopped. Other shell writes are reported at the end, as in Claude Code.
- Contains [#171](https://github.com/Reality-Rode/core/pull/171). Merge that first. After an update, repeat the plugin setup and trust the new hook.

## Verification

- `tests/codex_cli` runs Codex 0.180.0 with scripted replies: a reviewer's patch and shell write, a user's permission, an agent and its parent with assigned paths, and a broken or missing `packages` folder.
- A timeout, a missing script and a missing Python program were checked by hand on Linux.
- Not tested: a real model or account, the desktop app and macOS.
