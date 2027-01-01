<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

A chat in Codex or Claude Code can now say which feature its work belongs to, so the Projects page groups it there. Until now only a session that was started by hand could do that in a documented way.

## Changes

- A new `feature` command in the chat names an existing feature or makes one with `--new`. If the name is unknown, the answer lists the existing features.
- The chat's notes ask for this once, before the work starts, and only if the chat has no feature yet.
- Every role may run the command without asking the user, because it changes no limits. Anything chained to it still needs permission.
- In Codex, a new task and a helper agent take over the chat's feature, as they already do in Claude Code. `admit` has the option `--feature-from` for this. It reads one session and never refuses a start.

Naming a feature stays optional. The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

Hooks start these chats, so they can't pass `--feature` when they start, and nothing told them about the command for later.

## Subsystem Impact

- **All chat apps:** the session notes and the new command in `claude_hook.py`.
- **Codex:** the start of agents and new tasks in `codex_hook.py`.
- **Pipeline:** one option for `admit` in `session_hook.py`.
- **Documentation:** one sentence in the Codex and Claude Code guides.
- **Tests:** a known, an unknown and a new name, a role that only reads, a chained command, a role change, a new task and an agent. The affected tests and the tests with the real Codex CLI pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
