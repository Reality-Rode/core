<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

A new chat no longer waits while RealityRode saves an older, unfinished one, and it's no longer told about chats in which nothing happens. In a large project the first could hold up a new chat for many seconds.

## Changes

- An unfinished task of an ended or quiet chat is saved after another chat's reply, not when a chat starts. It's still saved exactly once, also after an interruption or when two chats finish at the same time.
- Saving it reads the project's files once instead of three times, and looks up the team once. If the project changed since the old chat's last reply, its Git check is skipped with a note, as before.
- If the app cuts a save off three times, RealityRode stops trying, so it can't slow down every reply.
- The note about other active chats in the same folder leaves out a chat whose task is recorded and one that ended. A new message brings the chat back.

The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

The first Codex test looked as if it hung, because the start of the chat saved an unfinished chat from the night before. Recorded chats stayed on the list of active ones, so a new chat was warned about work that was already over.

## Subsystem Impact

- **All chat apps:** the Stop and SessionStart hooks in `claude_hook.py`.
- **Pipeline:** the record of an abandoned task, the team lookup and the shared-folder note in `session_hook.py`. An ordinary Studio record still compares two reads of the files.
- **Documentation:** one sentence in the Codex and Claude Code guides.
- **Tests:** two chats at once, interruptions at each point, changes made in between, the number of reads, and which chats are listed. The affected tests and the tests with the real Codex CLI pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
