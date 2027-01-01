## Summary

The Projects page now shows Claude Code chats that wait for you, and gives chats and features readable names.

- **Needs you** lists a chat while it shows a permission prompt or a form, asks a question or shows a plan to approve. It leaves the list when you answer.
- **May be waiting** is a separate list for chats that only went quiet. They are not counted.
- **Names:** chats on the same Git branch become one feature, named after the chat or the branch. For example, `feat/login-page` shows as "Login page". Agents don't make up IDs, and your own names and choices always win.

This builds on the Needs you list of #137 and the shared files of #154 and #180.

## Changes

- [`packages/pipeline/src/pipeline/chat_signals.py:L1-L341`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/chat_signals.py#L1-L341) saves what a chat waits for, its title and its branch. The storage doesn't depend on Claude Code, so other apps can use it later.
- [`packages/pipeline/src/pipeline/claude_hook.py:L877-L891`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/claude_hook.py#L877-L891) calls it after each event and ignores any failure. The same file adds the `waiting` and `share` commands and `complete --name`.
- [`integrations/claude-code/hooks/hooks.json:L1-L225`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/integrations/claude-code/hooks/hooks.json#L1-L225) adds the `Notification` event and a second hook for questions and plans.
- [`integrations/claude-code/realityrode.py:L62-L73`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/integrations/claude-code/realityrode.py#L62-L73) runs that hook. It prints nothing and always succeeds, so it can't answer or block a prompt.
- [`packages/pipeline/src/pipeline/project_board.py:L454-L477`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/project_board.py#L454-L477) groups chats by branch, and [`packages/pipeline/src/pipeline/project_board.py:L1095-L1127`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/project_board.py#L1095-L1127) decides which chats are listed. Links to a feature's earlier ID still work.
- [`packages/pipeline/src/pipeline/needs_you.py:L141-L171`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/needs_you.py#L141-L171) reads the saved waits.
- [`packages/pipeline/src/pipeline/local_paths.py:L1-L76`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/local_paths.py#L1-L76) holds the path and Git folder checks that were in `project_board.py`, so that hooks start faster.
- [`packages/pipeline/src/pipeline/record_backup.py:L40-L41`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/src/pipeline/record_backup.py#L40-L41) leaves the waits out of backups.
- [`dashboard/src/components/projects/NeedsList.tsx:L1-L84`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/dashboard/src/components/projects/NeedsList.tsx#L1-L84) and [`dashboard/src/lib/needsYou.ts:L1-L208`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/dashboard/src/lib/needsYou.ts#L1-L208) show the two lists.
- [`packages/pipeline/tests/test_chat_signals.py:L1-L684`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/tests/test_chat_signals.py#L1-L684) and [`packages/pipeline/tests/claude_code/test_chat_signals_cli.py:L1-L86`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/packages/pipeline/tests/claude_code/test_chat_signals_cli.py#L1-L86) test the rules and the installed plugin in Claude Code itself.
- [`docs/ui-spec.md:L1-L266`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/docs/ui-spec.md#L1-L266) and [`integrations/claude-code/README.md:L1-L101`](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/integrations/claude-code/README.md#L1-L101) explain the lists, the names and what is saved.

## Why

A chat that waits for an answer looks the same as one that is working, unless you open it. With several chats open, one can wait for hours. Most of them were also called "Claude Code session", so the list alone would not have told you which one to open.

## Subsystem Impact

**To turn it on:** update the RealityRode checkout and the plugin, then start new chats. Chats without the plugin are not detected.

- **What is saved:** the session ID, the app, the kind of wait and the time, plus the chat's title, short name and Git branch. Prompts, questions, commands and tool names are never saved. A title in which RealityRode recognizes a password, key or path is not saved.
- **Start of a chat:** Claude gets two more notes and one more option, 392 characters or about 100 tokens by estimate.
- **Speed:** the hook after each tool takes as long as before, about half a second on the Windows test computer. Permission prompts, questions and quiet chats start one more hook of the same length.
- **Edit limits:** a read-only role can also run `waiting` and `complete --name` without a question to you. `share` still asks.
- **Codex, OpenCode and Grok Build** are unchanged. The [comparison of apps](https://github.com/Reality-Rode/core/blob/feat/chat-signals-signed/docs/provider-parity.md) lists the gaps.
- The first read of the Projects page after the update reads all records again, once.

Known limits:

- Claude Code reports a permission prompt only after about six seconds.
- After you deny a prompt, the chat stays listed until you send it a message.
- If Claude runs several tools at once, one that finishes can take a chat off the list while a prompt is still open.
- If the app closes without ending the chat, the chat stays listed for a day. It then moves to **May be waiting** for up to a week.

## Verification

On Windows, with made-up records:

- **Claude Code in a real terminal**, with the plugin installed: a permission prompt and a question each appeared in the list and left it after the answer. A denied prompt left at the next message. A quiet chat was only listed under **May be waiting**. No question or command text was in the saved files.
- **Claude Code run by a test host**, the way a desktop app runs it: `test_chat_signals_cli.py` passed.
- **Dashboard in a browser** at 375 and 1,024 pixels, light and dark: both lists, the empty list, the menu count, keyboard focus, an owner's rename that a later chat title did not replace, and a feature link that still worked after its chats were joined by branch.
- **Python:** the 1,445 tests for chats, hooks, the Projects page, sharing, records and backups passed, and 48 were skipped. An earlier full run had 7 failures. Six of them pass since #219. The last, `test_a_subject_in_another_encoding`, also fails on `main` on this Windows computer.
- **Dashboard:** 353 tests and the build passed.
- Code and security reviews approved the change after their findings were fixed.

**Not tested:** the Claude desktop app itself, real form dialogs, macOS and Linux beyond the checks on this pull request.
