## Summary

Grok Build, xAI's coding command, can now use RealityRode. Each session gets a role and its rules, has its edits checked and is recorded. Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/grok_hook.py:L27`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/packages/pipeline/src/pipeline/grok_hook.py#L27) reuses the Claude Code hook adapter and holds what differs in Grok Build.
- [`packages/pipeline/src/pipeline/grok_plugin.py:L26`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/packages/pipeline/src/pipeline/grok_plugin.py#L26) writes the plugin for this computer and adds the health check. The launcher and two skills are in `integrations/grok`.
- [`packages/pipeline/src/pipeline/claude_hook.py:L433`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/packages/pipeline/src/pipeline/claude_hook.py#L433) splits two steps out of the session start, so that Grok Build can use them. A session with assigned paths now also asks before it changes its limits through the OpenCode adapter, which was missing from that check.
- [`packages/pipeline/src/pipeline/redaction.py:L19`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/packages/pipeline/src/pipeline/redaction.py#L19) removes xAI keys from saved text.
- [`packages/pipeline/src/pipeline/records_move.py:L146`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/packages/pipeline/src/pipeline/records_move.py#L146) moves Grok Build sessions with the other records.
- [`.github/workflows/ci.yml:L288`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/.github/workflows/ci.yml#L288) runs the tests with the real program on Linux and Windows.
- [`docs/grok-build.md:L1`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/docs/grok-build.md#L1) is the guide. [`docs/provider-parity.md`](https://github.com/Reality-Rode/core/blob/feat/grok-sessions/docs/provider-parity.md) lists what works and what is missing.

## Why

RealityRode worked with Claude Code, Codex and OpenCode, but not with Grok Build.

## Subsystem Impact

- Grok Build drops text that a hook adds to a message. The role's rules therefore arrive with the first tool result, and edits are stopped until then. An answer without any tool call does not have the rules.
- Grok Build also loads RealityRode's Claude Code plugin, which can't start there and stops every tool call. The new plugin replaces it. The guide says how to turn it off without the new plugin.
- Nothing changes for people who do not install the plugin.

## Verification

- Grok Build 1.0.122 with scripted replies on Linux: admission, late role rules, a reviewer that cannot edit, agents, completion, a role change, a failing check, the size warning, a compaction and the knowledge server.
- Unit tests cover the adapter. The Claude Code, Codex and OpenCode adapter tests still pass.
- Not tested: a real model, an account, the full-screen terminal, the desktop app or a Mac. Token use and role agents are not built yet.
