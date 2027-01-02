# Use RealityRode with Codex

RealityRode gives each Codex session a role with rules, stops edits that the role does not allow and keeps a record of the work. You run no RealityRode commands for this.

It was tested offline with Codex 0.180.0 on Linux and Windows, with scripted replies instead of a real model. The desktop app's window and a Mac have not been tested.

## Install

1. Follow sections 1 and 2 of the [Claude Code guide](claude-code.md#1-check-what-you-need), but install [Codex](https://github.com/openai/codex) instead of Claude Code.

   The Codex plugin needs RealityRode 0.2.0 or later.
2. Create the plugin for your computer. This writes files to RealityRode's `data` folder and changes nothing in Codex.

   **Windows (PowerShell)**

   ```powershell
   & "$HOME\reality-rode\.venv\Scripts\python.exe" "$HOME\reality-rode\integrations\codex\realityrode.py" setup
   ```

   **macOS and Linux**

   ```bash
   "$HOME/reality-rode/.venv/bin/python" "$HOME/reality-rode/integrations/codex/realityrode.py" setup
   ```

   For another organization, put `--org=<organization>` before `setup`.
3. Run the two `codex plugin` commands it prints.
4. Review the RealityRode hooks and trust them. **Codex skips them until you do.**
   - **In a terminal:** start `codex` in your project and run `/hooks`.
   - **In the desktop app:** restart the app and open **Settings > Hooks**.

   Both use the same settings, so you do this once.
5. Start a new chat in your project and send a message. Then ask Codex to use `$realityrode:check`. It must end with "RealityRode is active". If not, it names each problem and its fix.

Codex turns the plugin on for every project. To choose projects instead, set `enabled = false` under `[plugins."realityrode@realityrode-local"]` in `~/.codex/config.toml`. Then add this to `.codex/config.toml` in each project you want:

```toml
[plugins."realityrode@realityrode-local"]
enabled = true
```

If you set up the RealityRode knowledge server by hand, remove that entry. The plugin has its own.

If an `AGENTS.md` file tells Codex to run `session_hook admit` and `record`, remove those lines. The plugin does this, and doing both records the work twice. The plugin also tells Codex to skip them.

## Work as usual

- **Name a role to get it**, at the start or later: "Start as the producer", "switch to QA", "be the 3D character artist". Small typos are fine. This also works for "Organization Manager" in a folder that is assigned to a team. Otherwise your first message chooses a role. Later messages keep it.
- **Roles that only read**, such as planner, reviewer and tester, cannot edit files.
- **Reading, plain test runs and RealityRode's own commands run without a question** in these roles. Tests run your project's code, and the record reports files that they change. For any other command, Codex shows you the command and a code. Reply with only `allow <code>` if you expected it. For a tool from another server, this allows every call to that tool. This lasts until the task or role changes.
- In a game project, a chat with a role that may edit files asks you which folders it may edit before its first edit. It asks again for each new task and for more folders. An unattended chat stops there until you answer.
- **If a role has assigned paths**, patches to other files are stopped. Other shell commands can still write there, and the record reports it.
- **A finished task** is recorded by Codex with its outcome, or with `$realityrode:complete`. Codex may ask you to allow the command, because it saves outside your project. If a chat ends or goes quiet for a day with an unfinished task, another chat saves it with an unknown outcome after one of its replies.
- **For a new task**, ask Codex.
- **To keep or send a chat**, ask Codex to copy it into a log. It saves your messages and its replies as one Markdown file in the RealityRode records, without tool output. Known forms of secrets are removed, but read the file before you send it.
- **Agents** that Codex starts get their own role and record. In a game project, an agent without its own role takes the chat's role. An agent may edit the chat's folders if its role allows that. See [role agents](#role-agents) to choose the role by name.
- **A session that grows too large** gets a warning during the work, by default at 100,000 and 150,000 tokens. You and Codex both see it. Compacting clears it.

## Role agents

You can give a project one Codex agent for each role, such as `rr-reviewer`, with the role's suggested model. Run the command from step 2 of the install, but replace `setup` with `agents --project "<your project folder>"`. It shows what it would write. Add `--write` to save the files.

The files go to `.codex/agents` in the project. Codex reads them only in a project you trust. Then ask, for example, "Use rr-reviewer to check this change". Use the update command below to refresh existing agents.

The plugin must be installed, because an agent file can't remove Codex's edit tools. The plugin gives the agent its role's rules and stops its edits.

## Update

Follow [the update steps](claude-code.md#update). From Codex plugin 0.4.0, the first reply in a new chat can tell you when the installed copy or this project's role agents need updating. The same reminder appears at most once a day unless the files change again. Older installations and hooks that Codex skips may give no reminder.

Run the command in the reminder in a terminal. For the first update from an older copy, use the command in step 2 of [Install](#install) with `setup --update --project "<your project folder>"` in place of `setup`. Keep any `--org` before `setup`. Have `codex` on your PATH. This runs the local plugin installation commands for you. Start a new chat afterwards.

The command refreshes only agents already in that project. It names files it leaves alone. Older agents have only a checksum of the role source, so RealityRode upgrades them automatically only if it can reproduce their contents. For a file it cannot verify, keep a backup outside the agents folder and review your changes before regenerating it with [role agents](#role-agents).

**When the command says to trust the hooks again**, open `/hooks` in the terminal or restart the desktop app and open **Settings > Hooks**. Review and trust the RealityRode hooks. Until then Codex skips them, so checks and recording stop.

Codex checks both the hook definition and the contents of the installed plugin. Changing even a copied skill or whitespace in `hooks/hooks.json` changed trust for all nine hooks in offline trials with Codex 0.179.0 and the desktop binary 0.180.0-alpha.5.1. Changing the Python script in the checkout that a hook runs left trust intact. A different script *path* changes the command inside the plugin. Project agents live outside the plugin and can be updated without renewing trust.

## Remove

```bash
codex plugin remove realityrode@realityrode-local
codex plugin marketplace remove realityrode-local
```

Your session records stay in the `data` folder.

Remove the plugin before you move or delete the RealityRode folder. Codex blocks messages and commands if it can't find the hook's file.

## Good to know

- **The check can miss an edit.** Codex runs a call if the hook takes longer than a minute or its Python program is gone. The record still reports changed files that the role does not allow.
- Token use appears in the usage report only for sessions inside the RealityRode folder. For other projects it shows as unavailable.
- Role instructions use some of your Codex usage in every session.
- To group work on the Projects page, Codex can run the `feature --session <key> --name "<name or id>"` command in its session notes once at the start, adding `--new` to create a feature.
- Records stay on your computer. They hold the actions taken and the names of changed files, not your messages. They also hold the chat's Git branch and whether it is waiting for you, which the dashboard's [Projects page](ui-spec.md#needs-you) shows. The name of a new task is the short summary Codex gives it.
