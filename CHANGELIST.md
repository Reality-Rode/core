## Summary

A long role now reaches a Claude Code chat whole. Before, a role whose required text was over 9,000 characters did not arrive at all, and the chat went on without its rules.

## Changes

- The plugin registers three more hooks at the start of a chat, at each message and for each new agent. A long role arrives in up to four numbered parts of 9,000 characters. Shorter roles arrive as before.
- Part 1 tells Claude to do no work and tell the user if a part is missing.
- Until every part has arrived, RealityRode refuses edits and most other calls. Reading, the check and recording still work. The next message sends the whole role again.
- If a role can never arrive, the refusal names the command that changes the role. That command, and the one that starts a new task, ask the user first.
- The `role`, `handoff` and `new-task` commands print up to 28,000 characters.

## Why

Claude Code limits the text of each hook to 10,000 characters. Required rules are never shortened, so a long role was refused with a warning at every message, while the chat kept working without it.

## Subsystem Impact

- Claude Code only. Codex, OpenCode and Grok Build are unchanged.
- Update the checkout and start a new chat. A chat that is already open keeps its old hooks until `/reload-plugins`.
- While a message is sent, the parts pass through a folder that only lives for that moment, `realityrode-parts` in Claude's settings folder.
- An ordinary message took 0.86 seconds instead of 0.76 on the Windows test computer (median of 34).

Known limits:

- If the first hook is stopped by the system, a message can wait up to 35 seconds.
- An agent whose role arrives incomplete has to be started again.
- Until a role has arrived, `new-task` accepts only a one-word task.

## Verification

- In the real Claude Code on Windows and Linux, a role of about 26,000 characters reached the model whole.
- Tests cover a first message, a compaction, a resumed chat, agents, repeated messages, two chats at once, missing parts and an older plugin.
