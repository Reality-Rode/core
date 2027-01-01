## Summary

A long role now reaches a Claude Code chat whole. Before, a role whose required text was over 9,000 characters did not arrive at all, and the chat went on without its rules. The Claude Code check also asks for less and says plainly when nothing is broken.

## Changes

- The plugin registers three more hooks at the start of a chat, at each message and for each new agent. A long role arrives in up to four numbered parts of 9,000 characters. Shorter roles arrive as before.
- Part 1 tells Claude to do no work and tell the user if a part is missing.
- Until every part has arrived, RealityRode refuses edits and most other calls. Reading, the check and recording still work. The next message sends the whole role again.
- If a role can never arrive, the refusal names the command that changes the role. That command, and the one that starts a new task, ask the user first.
- The `role`, `handoff` and `new-task` commands print up to 28,000 characters.
- In a role that may not edit, the Claude desktop app's two display tools, `wrap_up` and `update_plan`, and the plugin's own check command for the current chat no longer ask for permission. Only the exact names and the exact command pass.
- When token counts are not set up, the check first says that nothing is broken and no repair is needed. A refused repair no longer also says "Nothing to repair".
- On Windows, the check no longer prefers a `git` or `claude` program from the project folder.

## Why

Claude Code limits the text of each hook to 10,000 characters. Required rules are never shortened, so a long role was refused with a warning at every message, while the chat kept working without it. A first check in the desktop app also showed two permission prompts and a warning that looked like a fault, although everything worked.

## Subsystem Impact

- Claude Code only. Codex, OpenCode and Grok Build are unchanged.
- Update the checkout, then start new chats or run `/reload-plugins` in the open ones. An open chat whose role was too long to arrive has its edits refused until then, and the refusal says so. Open chats with shorter roles go on as before.
- While a message is sent, the parts pass through a folder that only lives for that moment, `realityrode-parts` in Claude's settings folder.
- An ordinary message took 0.86 seconds instead of 0.76 on the Windows test computer (median of 34).

Known limits:

- If the first hook is stopped by the system, a message can wait up to 35 seconds.
- An agent whose role arrives incomplete has to be started again.
- Until a role has arrived, `new-task` accepts only a one-word task.

## Verification

- In the real Claude Code on Windows and Linux, a role of about 26,000 characters reached the model whole.
- Tests cover a first message, a compaction, a resumed chat, agents, repeated messages, two chats at once, missing parts and a chat that was open during the update.
- Tests cover both display tools, changed forms of the check command and the new wording. These smaller changes were not tried in the real desktop app.
