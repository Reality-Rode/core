<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6Wg1FkG42Z7gtEjZVPvqUQ2Mt)_

## Summary

A project that starts RealityRode sessions by hand can now block changes in a Claude Code chat until the chat has started one. The refusal gives the exact command, so an agent can go on by itself. It is off until a project adds the hooks.

## Changes

- A new project hook, `session_gate`, refuses edits, commands that could change something and unknown tools while the chat has no open session. Reading and RealityRode's own session commands still work.
- The session must name the chat with `--claude-session`, so its work and token use can be matched. A helper agent can use its chat's session or its own.
- After a session is recorded, the next change needs a new one.
- After changes, Claude is reminded once to record the work. It can then stop with an unfinished task.
- `gate setup` prints the settings to add to a project. It changes nothing.
- `realityrode.py session record` splits a plain list such as `read_file,edit_file` into separate actions.

## Why

Projects that keep the manual start had only a written instruction, and chats skipped it. The plugin is the alternative, but in a game project it stops at the first edit until the user approves the folders, which halts an unattended chat. With this check, agents still name their own role and folders.

## Subsystem Impact

- **Claude Code only.** Nothing changes for projects that don't add the hooks, and the plugin stays as it is.
- **Not covered:** chats started in another folder, and changes made without Claude Code's own tools.
- **Existing chats:** once the hooks are added, an open chat needs a new session before its next change.
- **Speed:** each checked call took about 0.6 to 1 second in a quick test on Windows. It was not timed with hundreds of records.
- **Checks:** on Windows, the 14 new tests and 312 existing hook and plugin tests passed. One new test failed on Linux because of its own setup. That is fixed, and all 14 passed there, also on this commit. GitHub's checks passed on the earlier version, [PR 262](https://github.com/Reality-Rode/core/pull/262). It has not been tried in a real Claude Code chat.
- GPT-6.3 Astra wrote the code and tests, and Claude reviewed them.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gedqEUYxLR7qqoMFDq5
