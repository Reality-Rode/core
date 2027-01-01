<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Helper agents in a game project now have a role and can edit the folders that the user approved for the chat. Before, a general helper agent got no role there, and a role agent got no folders, so every edit was refused.

## Changes

- An agent without a role of its own starts in the chat's present role.
- An agent starts with the chat's assigned folders if its role may edit code and may have all of them. Otherwise it starts without folders.
- The chat's own limits still apply to its agents on every edit. An agent can't edit when the chat has ended, lost its folders or has a role that may not edit code.

The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

The harness gave such an agent a suggested role first and then switched it to the chat's role. In a game project roles can change only on a handoff or rework, so the switch was refused and the agent was left without a role.

## Subsystem Impact

- **Pipeline:** `claude_hook.py`, and the reply of a check-only `admit` in `session_hook.py`. Organizations without Studio roles work as before.
- **Documentation:** one line in the Codex and Claude Code guides.
- **Tests:** agents with and without their own role, inside and outside the folders, a chat without folders, a reviewer agent, a specialist with other folders, and a chat that ended or lost its limits. The affected tests and the tests with the real Codex CLI pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
