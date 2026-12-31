## Summary

Codex sessions get a role and a record without manual commands, as Claude Code sessions already do. Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/packages/pipeline/src/pipeline/codex_hook.py#L1) holds what differs from Claude Code: the provider, patches that change several files, agents and token use.
- [`packages/pipeline/src/pipeline/claude_hook.py:L79`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/packages/pipeline/src/pipeline/claude_hook.py#L79) turns fixed names into class settings, so Codex can reuse the adapter. Claude Code behaves as before.
- [`packages/pipeline/src/pipeline/codex_plugin.py:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/packages/pipeline/src/pipeline/codex_plugin.py#L1) writes the plugin for one computer and checks that it works. Codex has no plugin settings, so the files must name the Python program. They go to the ignored `data` folder.
- [`integrations/codex/realityrode.py:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/integrations/codex/realityrode.py#L1) starts the setup, hooks, knowledge server and check from the checkout.
- [`packages/pipeline/src/pipeline/session_hook.py:L79`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/packages/pipeline/src/pipeline/session_hook.py#L79) recognizes `exec_command`, Codex's shell tool.
- [`packages/pipeline/src/pipeline/records_move.py:L145`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/packages/pipeline/src/pipeline/records_move.py#L145) makes a records move wait for open Codex sessions too.
- [`docs/codex.md:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/docs/codex.md#L1) covers install, use, update and removal. [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/docs/provider-parity.md#L1) is updated.
- [`.github/workflows/ci.yml:L214`](https://github.com/Reality-Rode/core/blob/feat/codex-sessions/.github/workflows/ci.yml#L214) runs the real Codex offline on Linux and Windows.

## Why

A Codex session had a role and a record only if the agent remembered to run the commands, and a second `admit` could change its role.

## Subsystem Impact

New for Codex. Edits are **not** stopped before they happen. That is the next pull request.

- Contains [#167](https://github.com/Reality-Rode/core/pull/167) and [#169](https://github.com/Reality-Rode/core/pull/169). Merge those first.
- The user must trust the hooks in Codex, or they do not run.
- Token use is counted only for sessions inside the RealityRode folder, as before.

## Verification

- `tests/codex_cli` runs Codex 0.180.0 with scripted replies: install, admit, resume, agents, compaction, a long handoff, completion, failed admission, untrusted hooks and removal.
- Not tested: a real model or account, the desktop app, macOS and the trust question in `/hooks`.
