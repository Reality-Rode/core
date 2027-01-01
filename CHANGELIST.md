<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

A plain request for work in a game project now starts in a role that can do it. Before, "Import the walls and gates from the finished branch" started as a reviewer and "Model the new figure in Blender and export it" could start as a security reviewer. Neither may edit, and a game chat can't change its role later.

## Changes

- When the first message asks to make, change, fix, import, export or merge something, the chat starts in the best match among the roles that may edit: the workflow's steps and the specialists with tickets.
- If several specialists fit, the one that is clearly ahead gets the work. If none is ahead, the first step still gets it, as before.
- If no editing role stands out, the chat starts in the first step that may edit code.
- Programming work stays with the workflow's own roles, also when it mentions a specialist's subject, such as "Fix the bug where units walk through walls".
- Messages that name a role, ask for a plan, review, test, security check or explanation, or rule out edits keep the present choice. Other organizations choose as before.

The role still starts without folders, so the user approves those first. The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

"Model" matched the security role's `threat-model` tag, and "branch" and "merge" are review words. In other organizations a clear change request already started in a role that may edit, but a game project skipped that step.

## Subsystem Impact

- **Pipeline:** the start role for a Studio organization in `session_hook.py`.
- **Tests:** the reported messages, each exception, a clear lead, a tie, a game project without specialists and another organization. The affected tests pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
