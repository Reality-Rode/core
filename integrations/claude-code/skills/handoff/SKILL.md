---
name: handoff
description: Hand this RealityRode session to the next role in its workflow.
argument-hint: "[notes for the next role]"
disable-model-invocation: true
---

# Hand off to the next role

The user's notes: $ARGUMENTS

The RealityRode session notes in this conversation list the exact commands. If those notes are missing, RealityRode is not active here. Say so and suggest `/realityrode:check`. Do not make up a role or a session ID.

1. Check that the current role's work is finished. If something is open or a check failed, tell the user and stop.
2. Ask which files or folders the next role may edit, unless the user or the plan already said so. End a folder with `/` and separate several paths with commas.
3. Run the notes' handoff command. Include known acceptance checks with `--acceptance`. Put what was done, what was checked and what is left in `--text`, without credentials or private details. Use `--outcome passed` only if you saw the check succeed.
4. For a new role, start the named agent with only the returned brief. Fill missing details from the agreed task. Do not forward earlier messages or make the agent's edits. Send follow-ups to the same agent.
5. If RealityRode reports that no agent is available, follow the returned pack in this chat. Stop when the workflow is complete.
