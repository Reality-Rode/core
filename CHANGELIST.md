## Summary

Claude Code is stopped before it makes an edit that its role does not allow.

## Changes

- `packages/pipeline/src/pipeline/claude_hook.py` handles `PreToolUse`. It refuses file edits when the role may not edit or the file is outside the assigned paths, and tells Claude what to do instead. Links, `..`, letter case and Windows path spellings are resolved first.
- Roles without edit rights can run a small set of reading commands. The user decides about other shell commands, and about tools and MCP servers that RealityRode does not know.
- A subagent works inside its parent's current assigned paths. If its type suggests no role, it takes the parent's current role.
- An edit is refused if the session was not admitted or its limits cannot be read. Claude Code 2.1.295 or later is required, because older versions let a call through when its hook crashes.
- `session_hook.py` and `watchdog.py` share one list of edit tools, which now includes `NotebookEdit`. Records from tools such as `apply_patch` and `multiedit` now count as edits.
- Atomic session saves wait briefly when another process is reading the file on Windows.
- `session_hook.py --with-session-file` adds the saved session's path to a reply.

These checks guide a cooperative agent. They are not a security sandbox. The Git check at the end of a task stays the final evidence. The hook is not registered for users until CC-06.

## Verification

- Unit tests cover roles, subagents, handoffs, paths, links, shell commands, unknown tools, damaged data and old versions.
- Tests with the real Claude Code CLI, offline, show that a reviewer's `Edit`, `Write` and `NotebookEdit` leave files unchanged, an implementer can edit only assigned paths, and a crashed or timed-out hook blocks the edit.
- On Windows, 95% of checks finished within 300 ms.
