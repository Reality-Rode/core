## Summary

A chat that starts with a check or a greeting no longer stays in the planner role. The first message that clearly asks for something chooses the role.

## Changes

- A role that was only the default, because no message suggested one, now lasts until a later message clearly suggests another. Its limits apply until then, and it changes only once.
- A role that may edit files needs a message that starts with a request for a change, such as "Fix the total function", and sets no limit.
- Pasted text in tags or code fences, quoted lines and notices do not choose a role. A chat that scheduled messages to itself keeps the role it has.
- RealityRode's own commands, such as the check, no longer count as the request. A limit written next to one still counts.
- A role that a message, the user, a workflow or a handoff chose does not change.
- If the later change is refused, the work so far stays open for its real outcome, as it does for the `role` command.

## Why

The setup guides say to run the check first. That chose the planner role for the whole chat, so the first real request was refused.

## Subsystem Impact

Role choice in the hooks of Claude Code, Codex, OpenCode and Grok Build. The Codex plugin's files do not change.

## Verification

Tests cover each provider's first messages, limits, pasted text, scheduled messages and large messages.
