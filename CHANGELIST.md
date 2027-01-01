## Summary

Provider preferences are now tested in the real Codex program, and a Codex or Claude Code session can pass on an exception that the owner allowed.

## Changes

- `new-task`, `role` and `handoff` of the Claude Code and Codex plugins accept `--provider-exception "<reason>"`. Before, a refusal told the session to use this option, but the plugin commands did not know it.
- The refusal says what to do for a command and for the first message of a chat. The docs say that the environment variable allows every role until the application is restarted without it.
- New tests run Codex 0.180.0 against a local stand-in for its model service. They cover a warning, the other roles' providers, a refusal that blocks edits, an exception, a role change, a handoff, a role agent's preferred model and the saved records.
- `docs/organization-manager.md` explains how to allow an exception.

## Why

Preferences were tested for the shared code and for Claude Code, but not in Codex itself.

## Subsystem Impact

The Claude Code and Codex plugins, only for roles that require another provider. No shipped role does. An exception is still a recorded note, not a security check.

Known limit, also before this change: if a role change or new task is refused, the work before it is already recorded with the outcome `unknown`, and `complete` cannot change it. A handoff keeps its outcome.
