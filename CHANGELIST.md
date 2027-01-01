## Summary

The Projects page now lists Codex, OpenCode and Grok Build chats that wait for you, and shows the short names that their assistants give them. Until now only Claude Code chats had this. Part of #162.

## Changes

- `chat_signals.py` saves waits and names for all four applications. `claude_hook.py` holds the shared part, so `complete --name`, `waiting` and `share` now work in every plugin.
- **Codex:** the plugin has a new hook for permission prompts. Questions in plan mode show too. A thread's name is not used, because Codex does not say who wrote it.
- **OpenCode:** the plugin passes on questions, permission prompts and their answers. If several are open at once, the chat stays listed until the last one is answered. Titles are not used, because OpenCode writes them from your first message.
- **Grok Build:** the plugin has new hooks for notices and cancelled turns. Only a title that you gave the chat is used, because Grok Build's own title can repeat your first message.
- `project_board.py` names a chat without a title after its application, such as "Codex chat (reviewer)".
- The assistants' notes at the start name the three commands. This adds about 400 characters to each main chat.
- The guides say what is saved, and `docs/provider-parity.md` has the new results.

## Why

A chat that waits for an answer was easy to miss in every application except Claude Code.

## Subsystem Impact

The four plugins, their hook adapters and the Projects page.

- **Repeat the setup of the Codex and Grok Build plugins after the update.** They keep their own copy of the hooks. In Codex, trust all RealityRode hooks again in `/hooks`: it skips them until you do, so chats have no role and no edit check meanwhile. Until you repeat the setup, chats work as before, without permission prompts on the page.
- OpenCode loads its plugin from the checkout and needs only a new session.
- No prompt, question or command is saved. Only the application, the session, the kind of wait and the time are.
- RealityRode's own question about a call is a normal reply in Codex and OpenCode, so such a chat shows under **May be waiting**.

## Testing

- New tests run the real Codex 0.180.0, OpenCode 1.19.6 and Grok Build 1.0.122 offline. Each holds a permission prompt and a question open, checks the saved wait, answers and checks that it is gone.
- An independent review on Windows found seven points. Fixed: titles that can repeat a message, a linked folder that kept the role out of OpenCode, several open prompts in OpenCode, and two hooks that save at the same moment. A second look found one medium and six small points: a folder without write access could hold a hook until its time limit. Those are fixed too, except for titles that an unmerged version of this change saved. `docs/ui-spec.md` names what stays: with several calls at once in the other applications, a chat can leave the list too early. Each Codex permission prompt waits about 0.3 seconds for its hook.
- After those fixes the tests of the changed parts passed on Linux, and a new one holds a question and a permission prompt open in OpenCode at the same time.
- The full pipeline suite on Linux ran 4,556 tests without a fault. Seven others failed: five only had an outdated placeholder and pass now, with all 54 tests of the three applications. Two can't run as root, which this computer requires.
- Not tested: real accounts and models, macOS, the Codex desktop app and the terminal windows of the three applications.
