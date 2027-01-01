<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Codex chats now get the role that the user names, and they stop asking for approval codes that protect nothing. Six natural chats with the real Codex on a test game project needed 21 codes before this change and 3 after it. Those 3 approve the folders a chat may edit.

## Changes

- **Named roles.** "Start this session as the X", "be the X", "switch to X" and similar requests give that role, at the start or later, small typos included. This works for Organization Manager too, which no chat could reach through the hooks before. Talk such as "you're right, go ahead" or "I want the character to jump higher" does not change the role.
- **Role changes go through.** Game project chats can change role by starting a new record for the next role. A change that would be refused is refused before anyone is asked. Folders that the user approved do not carry over.
- **Fewer questions.** Reading, plain test runs, harmless commands joined in one call and RealityRode's own commands run without a question. Assigning folders, wider edit rights and commands that may write still ask. In Codex and OpenCode, the model is first told to try a simpler command.
- **Codes belong to one chat or agent**, are random and survive the end of a reply. One code still covers a tool from another server until the task or role changes.
- **`save-chat`** writes the chat's messages to one Markdown file in the organization's records, with known forms of secrets removed.
- **Organization Manager** keeps working when other chats change or commit files in the same folder. Its record says that files changed or HEAD moved, and no longer counts that as a violation. Chats can run its commands through `org-edit` in the hook.
- **Specialist ticket roles** belong to a derived team, so they can be named.

## Why

A chat opened with a misspelled "Start this session as the Organization Manager" became a QA tester. It then asked for a code to change role, and the approved change was refused. Reading help and copying the chat to a log needed codes too.

## Subsystem Impact

- **Pipeline:** `claude_hook.py`, `codex_hook.py`, `session_hook.py`, `manager_session.py`, `team_maps.py`, `authoring.py`, `orgs.py`, `redaction.py` and a new `named_role.py`. The same rules apply in Claude Code, Codex and OpenCode.
- **What is looser than before:**
  - Roles that only read may run plain test commands without a question. Tests run project code. The role still cannot edit files itself, options that load other code or write files still ask, and the record reports files that change.
  - `save-chat` and `share` run without a question. Both write only to the records.
  - An approval now lasts until the task or role changes. Before, it also ended when folders were assigned.
  - Organization Manager only notes changes that other chats make in the folder.
- **Windows:** the first `.local` folder and proposal previews take the access rights of their parent folder, so they also work in a restricted sandbox. New organization folders stay private.
- **Codex plugin:** its own files don't change, so setup and hook trust stay as they are.
- **Docs:** the Codex, OpenCode and Claude Code guides describe the new behavior.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
