<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6Wg1FkG42Z7gtEjZVPvqUQ2Mt)_

## Summary

The project instructions that Studio writes into a project's `AGENTS.md` now tell agents to name the feature when they start a session.

## Changes

- The instructions explain `--feature`, `--new-feature`, `--reviews` and how to list the existing features.
- They also tell Claude Code chats to add `--claude-session`, which the session gate needs to recognize the chat.

## Why

#268 and #269 let a session name its feature and require one in Claude Code chats that use the gate. The written instructions did not mention it, so those chats would learn it only from a refused change. Other apps, such as Codex, have no gate and would leave the feature out.

## Subsystem Impact

- **Project instructions:** Studio offers an update for projects that already have them. Nothing in a project changes until the update is applied.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gedqEUYxLR7qqoMFDq5
