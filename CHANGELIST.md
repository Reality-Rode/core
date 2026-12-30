## Summary

Work package CC-04 of the Claude Code compatibility plan. A hook adapter admits Claude Code sessions, gives them their role and records them, with no manual commands. CC-06 will register the hooks for users.

## Changes

- `packages/pipeline/src/pipeline/claude_hook.py` handles session, prompt, tool, subagent and stop events. It admits once per task and adds the role pack to the conversation, again after resume or compaction.
- Each task gives one record. Hooks always record the outcome as `unknown`. `complete` sets a checked outcome.
- `new-task`, `role` and `check` are explicit commands. A failed hook shows a notice in the session.
- The local draft keeps tool names and paths. Prompts, tool input and tool output are not saved, so a first task is recorded as "Claude Code session".

- `packages/pipeline/src/pipeline/session_hook.py` locks the run log. Records written at the same moment could be lost on Windows. `admit --label`, `record --expected-turn` and `record --git-check-note` are new options for the adapter.

## Verification

- `tests/test_claude_hook.py` replays saved hook inputs.
- `tests/claude_code/test_claude_hook_cli.py` runs the real CLI offline: admission, parallel subagents, compaction and a visible failure.
