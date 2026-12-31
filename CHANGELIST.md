## Summary

The OpenCode plugin now adds an agent for each role, such as `rr-reviewer`. Closes [#187](https://github.com/Reality-Rode/core/issues/187). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/opencode_plugin.py:L46`](https://github.com/Reality-Rode/core/blob/feat/opencode-role-agents/packages/pipeline/src/pipeline/opencode_plugin.py#L46) turns the current roles into OpenCode's agent settings. The health check names a role that cannot be used.
- [`integrations/opencode/realityrode.js:L38`](https://github.com/Reality-Rode/core/blob/feat/opencode-role-agents/integrations/opencode/realityrode.js#L38) adds them each time OpenCode starts.
- [`packages/pipeline/src/pipeline/claude_agents.py:L40`](https://github.com/Reality-Rode/core/blob/feat/opencode-role-agents/packages/pipeline/src/pipeline/claude_agents.py#L40) shares its description of a role. The files for Claude Code and Codex are unchanged.
- [`docs/opencode.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-role-agents/docs/opencode.md#L1) explains how to use an agent. [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-role-agents/docs/provider-parity.md#L1) is updated.

## Why

In OpenCode, the user could not choose an agent's role by name.

## Subsystem Impact

- The issue proposed files with a preview. OpenCode lets a plugin add agents, so no files are written and a changed role needs no new setup.
- Read-only roles have no edit tools. The edit check still covers their shell commands.
- The agents use the session's model, because a suggested model may not exist in the user's OpenCode. The user's own settings for an agent win.
- OpenCode starts about half a second later.

## Verification

- OpenCode 1.19.6 with scripted replies: `rr-reviewer` got the reviewer's rules, had no edit tools, and its shell write was refused.
- Unit tests: every active role has an agent.
- Not tested: a real model, an account or a Mac.
