## Summary

If a role change or a new task is refused, the work before it stays open. It can still be completed with its real outcome.

## Changes

- The plugins for Claude Code, Codex, OpenCode and Grok ask whether a `role` or `new-task` command would be refused before they record the work so far. Before, they recorded it with the outcome `unknown` first, and `complete` could not change that.
- `session_hook admit` and `switch` have `--check-only`. It reports a refusal and changes nothing. `admit --check-only` is for a new session: an existing one always passes, and it is not available for the Organization Manager.
- This covers every refusal, such as an unknown role, not only a provider preference.

## Why

A refused role change from an implementer that had finished its work left only a record with the outcome `unknown`.

## Subsystem Impact

The `role` and `new-task` commands of the plugins. A command that is allowed records the same as before. A handoff already takes the outcome of the work, so it is unchanged.
