<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6Wg1FkG42Z7gtEjZVPvqUQ2Mt)_

## Summary

In projects that use the session gate, every helper agent that makes changes now needs its own RealityRode session with a feature.

## Changes

- The chat's open session no longer covers its helpers. A helper can still read without a session.
- The refusal gives the helper its full `admit` command, with its own chat and agent ID and the chat's feature.
- A new `SubagentStop` hook reminds a helper once to record its session after it made changes, as `Stop` does for the chat.

## Why

Work by a helper was recorded as the chat's work, under the chat's role. The records could not show which role did what, or what it cost.

## Subsystem Impact

- **Session gate:** helpers in projects that already use it need their own session after this update.
- **Setup:** run `gate setup` again and add the `SubagentStop` group to the project's settings to get the reminder. Without it, everything else works.
- Not tried with a helper in a live chat yet.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gedqEUYxLR7qqoMFDq5
