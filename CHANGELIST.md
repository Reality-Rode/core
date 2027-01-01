<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

A game project's chat can now edit files in the folders that the user approves. Before, a role such as gameplay engineer started without folders, every edit was refused, and nothing in the chat could change that.

## Changes

- A new `assign` command adds files or folders to an open Studio ticket. It keeps the role and the task.
- It refuses workflow sessions, roles that may not edit code, paths outside the project, in `.git` or behind links, and folders outside a specialist's limits. It first checks the work so far, so an approval never covers an earlier edit.
- The chat's notes and a refused edit name the exact command. The user decides about every call: Claude Code shows its question, and Codex asks for `allow <code>`. The question lists the paths.
- In Codex, earlier `allow` answers end when folders are added.
- The guides say that an unattended chat stops there until the user answers.

Workflow sessions still get folders only on a handoff or rework. The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

In a game project every chat starts as a ticket, and a ticket could get folders only when it started. Hooks start the chat, so no folders were ever given.

## Subsystem Impact

- **Pipeline:** `session_hook.py` has the command, `claude_hook.py` and `codex_hook.py` ask for it.
- **Documentation:** the Codex and Claude Code guides.
- **Tests:** the whole route through the Codex hook in an organization from the game template, each refusal, and an agent under a chat without folders. The new tests fail on the old code. The affected tests and the tests with the real Codex CLI pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
