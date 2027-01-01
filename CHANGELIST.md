## Summary

The Claude Code check asks for less and says plainly when nothing is broken.

## Changes

- In a role that may not edit, the Claude desktop app's two display tools, `wrap_up` and `update_plan`, no longer ask for permission. They only show text in the chat. Only their two exact names pass.
- The plugin's own check command for the current chat no longer asks either, because it only reads. Any other argument, command or path still asks, and so does the repair.
- When token counts are not set up, the check first says that nothing is broken and no repair is needed.
- A repair that was refused no longer also says "Nothing to repair".
- On Windows, the check no longer prefers a `git` or `claude` program from the project folder.

## Why

A first check showed two permission prompts and a warning that looked like a fault, although everything worked.

## Subsystem Impact

The Claude Code hooks, the plugin's check and the repair. Codex, OpenCode and Grok Build keep their own lists of tools.

## Verification

Tests cover both tool names, changed forms of the check command, and the new wording.
