# Use RealityRode with Grok Build

RealityRode gives each Grok Build session a role with rules, stops edits that the role does not allow and keeps a record of the work. You run no RealityRode commands for this.

This is for Grok Build's `grok` command. Grok Bot is a different app without these hooks.

It was tested offline with Grok Build 1.0.122, with `grok -p` and scripted replies instead of a real model. The full-screen terminal, the desktop app, a real account and a Mac have not been tested.

## Install

1. Follow sections 1 and 2 of the [Claude Code guide](claude-code.md#1-check-what-you-need), but install [Grok Build](https://docs.grok.com/build/overview) instead of Claude Code.
2. Create the plugin for your computer. This writes files to RealityRode's `data` folder and changes nothing in Grok Build.

   **Windows (PowerShell)**

   ```powershell
   & "$HOME\reality-rode\.venv\Scripts\python.exe" "$HOME\reality-rode\integrations\grok\realityrode.py" setup
   ```

   **macOS and Linux**

   ```bash
   "$HOME/reality-rode/.venv/bin/python" "$HOME/reality-rode/integrations/grok/realityrode.py" setup
   ```

   For another organization, put `--org=<organization>` before `setup`.
3. Run the `grok plugin install` command it prints.
4. Start `grok` in your project and trust the folder when it asks. **Grok Build skips the hooks until you do.**
5. Send a message, then run `/realityrode:check`. It must end with "RealityRode is active". If not, it names each problem and its fix.

The plugin is on in every project. To turn it off, run `grok plugin disable realityrode`.

## Work as usual

- **Your first message chooses a role.** Later messages keep the role.
- **The role's rules arrive with the first tool result**, because Grok Build does not let a plugin add text to your message. Until then, edits and most commands are stopped, and Grok is told to list the folder first. An answer without any tool call does not have the rules.
- **Roles that only read**, such as planner, reviewer and tester, cannot edit files.
- **Other commands, including tests, need your permission** in these roles. Grok Build asks you, even if you approve everything automatically. In a `grok -p` run nobody can answer, so the command is stopped and Grok says what it could not do. If you start a session in the terminal and resume it with `grok -p`, the run ends at such a command instead.
- **If a role has assigned paths**, edits to other files are stopped. Other shell commands can still write there, and the record reports it.
- **A finished task** is recorded by Grok with its outcome, or with `/realityrode:complete`. A task that is never completed is saved later with an unknown outcome.
- **For a new task or another role**, ask Grok. Its session notes hold the commands.
- **Agents** that Grok starts get their own role and record. The plugin adds one agent for each role, with the role's suggested model. Ask, for example, "Use rr-reviewer to check this change". If your account does not have the model, Grok Build uses the one of your session.
- **A session that grows too large** gets a warning during the work, by default at 100,000 and 150,000 tokens. Compacting clears it.

## Update

Follow [the update steps](claude-code.md#update), then start a new session. If the release notes mention the Grok Build plugin, or you changed your organization's roles, also repeat steps 2 and 3. Grok Build keeps its own copy of the plugin's files.

## Remove

```bash
grok plugin uninstall realityrode --confirm
```

If you also have RealityRode's plugin for Claude Code, turn it off for Grok Build. Otherwise it stops every tool call there. In `~/.grok/config.toml`, change the `[plugins]` section to this:

```toml
[plugins]
disabled = ["realityrode"]
```

Keep any other plugin names in that section. Remove this line if you install the Grok Build plugin again. Claude Code is not affected.

Your session records stay in the `data` folder. Remove the plugin before you move or delete the RealityRode folder. Otherwise Grok Build stops every tool call, because it can't find the edit check.

## Good to know

- **If RealityRode fails, edits and commands are stopped.** To work without it, turn the plugin off.
- **Grok Build also loads plugins that you turned on in Claude Code.** RealityRode's Claude Code plugin can't work there and stops every tool call. This Grok Build plugin has the same name and replaces it, so you can use both applications. Without this plugin, turn the other one off as described under [Remove](#remove).
- Token use is measured without extra setup, also for each agent. RealityRode reads the counts that Grok Build saves at the end of a reply, and keeps them in `grok-usage` in the `data` folder. So the last reply of an open chat shows after your next message. The report leaves the cost empty if it has no price for the model.
- Role instructions use some of your Grok usage in every session.
- Records stay on your computer. They hold the actions taken and the names of changed files, not your messages. They also hold a title that you gave the chat, the chat's Git branch and whether it is waiting for you, which the dashboard's [Projects page](ui-spec.md#needs-you) shows. The name of a new task is the short summary Grok gives it.
