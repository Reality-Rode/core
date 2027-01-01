## Summary

Provider preferences are now tested in the real Codex program, and a Codex or Claude Code session can pass on an exception that the owner allowed.

## Changes

- `new-task`, `role` and `handoff` of the Claude Code and Codex plugins accept `--provider-exception "<reason>"`. Before, a refusal told the session to use this option, but the plugin commands did not know it.
- The refusal says that the environment variable must be set before the application starts.
- New tests run Codex 0.180.0 against a local stand-in for its model service. They cover a warning, the other roles' providers, a refusal that blocks edits, an exception, a role change, a handoff, a role agent's preferred model and the saved records.
- `docs/organization-manager.md` explains how to allow an exception.

## Why

Preferences were tested for the shared code and for Claude Code, but not in Codex itself.

## Subsystem Impact

The Claude Code and Codex plugins, only for roles that require another provider. No shipped role does. An exception is still a recorded note, not a security check.
