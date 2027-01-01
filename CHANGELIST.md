<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Two faults from the first Codex test are fixed, and a chat can now say which feature its work belongs to. A record now names the files that a chat changed in another worktree, and a new chat no longer waits while RealityRode saves an older, unfinished one.

## Changes

**Files in another worktree**

- The Git check in a record has a new list, `reported_worktree_edits`, with the worktree's folder name and the path in it. The chat app reported these edits and Git did not check them, so they never change whether the check passed.
- Files in other repositories, outside any repository or in a removed worktree are not listed. No full path is saved.
- `session_hook record --actions "read_file,edit_file"` stores two actions instead of one. JSON input works as before.

**Old chats**

- An unfinished task of an ended or quiet chat is saved after another chat's reply, not when a chat starts. It's still saved exactly once, also after an interruption or when two chats finish at the same time.
- Saving it reads the project's files once instead of three times, and looks up the team once. If the project changed since the old chat's last reply, its Git check is skipped with a note, as before.
- If the app cuts a save off three times, RealityRode stops trying, so it can't slow down every reply.
- The note about other active chats in the same folder leaves out a chat whose task is recorded and one that ended. A new message brings the chat back.

**Features**

- A new `feature` command in a chat names an existing feature or makes one with `--new`. If the name is unknown, the answer lists the existing features.
- The chat's notes ask for this once, before the work starts, and only if the chat has no feature yet. Naming a feature stays optional.
- Every role may run the command without asking the user, because it changes no limits. Anything chained to it still needs permission.
- In Codex, a new task and a helper agent take over the chat's feature, as they already do in Claude Code. `admit` has the option `--feature-from` for this.

The dashboard loads the new list of files but doesn't show it yet. The files of the Codex plugin don't change, so nobody has to repeat its setup or trust its hooks again.

## Why

The Git check covers only the folder where the chat started, and the Codex app often makes a worktree for its changes. The first Codex test also looked as if it hung, because the start of the chat saved an unfinished chat from the night before. Hooks start these chats, so they can't pass `--feature` when they start, and nothing told them about the command for later.

## Subsystem Impact

- **All chat apps:** the SessionStart and Stop hooks, the session notes and the new command in `claude_hook.py`, and the start of agents and new tasks in `codex_hook.py`.
- **Pipeline:** `record`, the record of an abandoned task, the team lookup, the shared-folder note and one option for `admit` in `session_hook.py`, and a helper in `studio_worktrees.py`. What a role may edit stays the same, and an ordinary Studio record still compares two reads of the files.
- **Records:** old records without the new list load as before.
- **Documentation:** short additions to the Codex and Claude Code guides.
- **Tests:** edits in and outside other worktrees, two chats at once, interruptions at each point, the number of reads, which chats are listed, and known, unknown and new feature names. The affected tests and the tests with the real Codex CLI pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
