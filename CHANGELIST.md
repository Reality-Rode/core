## Summary

Everyday requests in Claude Code, such as "Rename this function" or "Update the README", start with a role that may edit files.

## Changes

- [`claude_hook.py`](https://github.com/Reality-Rode/core/blob/fix/claude-first-role/packages/pipeline/src/pipeline/claude_hook.py): a first message or new task that does not ask for a read-only role starts as the implementer. A request to write tests does too, because the tester may not edit files.
- Requests to plan, review or run tests keep their read-only roles. Agents and assigned paths are unchanged.
- An organization without an implementer keeps the role it had.

## Why

Found in the CC-15 trial. When a message named no role, the session started as the planner and refused the edit the user had just asked for.

This gives unclear requests edit rights that they did not have before. Claude Code still asks the user before edits, as it does without RealityRode.

## Subsystem Impact

Claude Code sessions only. Role suggestions for other providers are unchanged.

## Verification

- The Claude hook tests pass, including nine new cases.
- The ten trial tasks with real Claude Code sessions are being repeated on this branch.
