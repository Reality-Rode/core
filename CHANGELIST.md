## Summary

RealityRode now admits, briefs and records OpenCode sessions from a plugin. Closes [#185](https://github.com/Reality-Rode/core/issues/185). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`integrations/opencode/realityrode.js:L13`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/integrations/opencode/realityrode.js#L13) is the plugin. It passes OpenCode's events to the hook adapter, adds the role to each request, and adds two commands and the knowledge server.
- [`packages/pipeline/src/pipeline/opencode_hook.py:L16`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/packages/pipeline/src/pipeline/opencode_hook.py#L16) holds what differs from the Claude Code adapter.
- [`packages/pipeline/src/pipeline/opencode_plugin.py:L25`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/packages/pipeline/src/pipeline/opencode_plugin.py#L25) writes the plugin file for this computer and has the health check.
- [`docs/opencode.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/docs/opencode.md#L1) is the setup guide. [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/docs/provider-parity.md#L1) is updated.
- [`.github/workflows/ci.yml:L251`](https://github.com/Reality-Rode/core/blob/feat/opencode-sessions/.github/workflows/ci.yml#L251) runs the new tests on Linux and Windows.

## Why

In OpenCode, a role and a record existed only if the agent ran the commands itself. A later message could also change the role.

## Subsystem Impact

- The user adds one line to their OpenCode settings. Nothing changes for people who don't.
- The plugin does not stop edits yet. That is [#186](https://github.com/Reality-Rode/core/issues/186), and the guide says so.
- Token use is not read yet. That is [#188](https://github.com/Reality-Rode/core/issues/188).

## Verification

- OpenCode 1.19.6 with scripted replies: setup, a first and a resumed session, an agent, completion, a role change, both failure messages and removal.
- Unit tests: the provider, the context file, edited files and the setup file.
- Not tested: a real model, an account or a Mac.
