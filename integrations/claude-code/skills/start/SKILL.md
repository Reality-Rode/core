---
name: start
description: Start a new RealityRode task in this session, or choose its role.
argument-hint: "[task or role]"
disable-model-invocation: true
---

# Start a RealityRode task

RealityRode admits a session by itself on the first message. Use this skill for a new, unrelated task or to change the role.

The user's request: $ARGUMENTS

The RealityRode session notes in this conversation list the exact commands. If those notes are missing, RealityRode is not active here. Say so and suggest `/realityrode:check`. Do not make up a role or a session ID.

1. If the request names a role, run the notes' command to change role with that role's ID.
2. Otherwise run the notes' command for a new task with a short summary. Leave out credentials and private details.
3. Read the role pack that the command prints. Tell the user the role, its required policies and what it may not do. Follow them from now on.

Claude Code may ask the user to allow the command, because it can lift the limits of the current role.
