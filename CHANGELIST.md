## Summary

Each RealityRode role can now be a Codex agent, such as `rr-reviewer`. Closes [#183](https://github.com/Reality-Rode/core/issues/183). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/claude_agents.py:L40`](https://github.com/Reality-Rode/core/blob/feat/codex-role-agents/packages/pipeline/src/pipeline/claude_agents.py#L40) also writes Codex's agent files. The files for Claude Code are unchanged.
- [`integrations/codex/realityrode.py:L12`](https://github.com/Reality-Rode/core/blob/feat/codex-role-agents/integrations/codex/realityrode.py#L12) gets an `agents` command, which shows a preview unless `--write` is given.
- [`docs/codex.md:L49`](https://github.com/Reality-Rode/core/blob/feat/codex-role-agents/docs/codex.md#L49) explains the setup. [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/codex-role-agents/docs/provider-parity.md#L1) is updated.

## Why

Claude Code had one agent for each role. In Codex, the user could not choose an agent's role by name.

## Subsystem Impact

- The files are optional and go into a project's `.codex/agents` folder. Files that someone else wrote are never changed.
- A Codex agent file cannot remove the edit tools. The plugin's edit check stops a read-only agent.

## Verification

- Codex 0.180.0 with scripted replies: `rr-reviewer` ran on its own model with the reviewer's rules, and its patch and shell write were refused.
- Unit tests: every role, a preview, a removed role and an unusable model hint.
- Not tested: a real model or account.
