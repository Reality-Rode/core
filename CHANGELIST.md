<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_01PNKUHGJFYrMn2DTrFvYQBA?thread=cmsg_01PNKUHGJFYrMn2DTrFvYQBANVdEHVn9w7Rod1Rp6u4fes)_

## Summary

The Producer in a game project can now register a new task without being blocked. Before, RealityRode refused the command, or asked the user about it, because the Producer may not edit code.

## Changes

- `new-task` accepts `--keep-role`. The chat stays the Producer, whatever the task's text says, and the task gets its own record.
- The Producer's session notes and reminders give this command. If the Producer uses the old form, the refusal names the new one.
- Only the exact command for the Producer's own chat passes. Chained commands, other chats, helper agents, closed chats and every other role are treated as before.
- The command refuses if the new task would not keep the Producer's limits.

## Why

`new-task` picks a role from the task's words. "Redesign the horse" could turn the Producer's chat into an artist or engineer, so the command was treated as a way around the role's limits. Keeping the role removes that risk, so the user does not need to decide.

## Subsystem Impact

- **Pipeline:** the shared hook adapter in `claude_hook.py`, so Claude Code, Codex, OpenCode and Grok Build all change.
- **Permissions:** the Producer's role card is unchanged. It still can't edit code, change roles, assign folders, merge or release without the user.
- **Not changed:** an agent that the Producer starts still can't edit files, because an agent never has more rights than its chat.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5geft6vJ4mNtntxkNHmf
