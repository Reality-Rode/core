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
3. Run the notes' handoff command. Put what was done, what was checked and what is left in `--text`, without credentials or private details. Use `--outcome passed` only if you saw the check succeed.
4. Read the new role pack and follow it. Tell the user the new role and its assigned paths.
