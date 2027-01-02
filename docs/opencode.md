# Use RealityRode with OpenCode

RealityRode gives each OpenCode session a role with rules, stops edits that the role does not allow and keeps a record of the work. You run no RealityRode commands for this.

It was tested offline with OpenCode 1.19.6 on Linux and Windows, with scripted replies instead of a real model. It has not been tested on a Mac.

## Install

1. Follow sections 1 and 2 of the [Claude Code guide](claude-code.md#1-check-what-you-need), but install [OpenCode](https://opencode.ai/docs/) instead of Claude Code.
2. Create the plugin file for your computer. This writes one file in the RealityRode folder and changes nothing in OpenCode.

   **Windows (PowerShell)**

   ```powershell
   & "$HOME\reality-rode\.venv\Scripts\python.exe" "$HOME\reality-rode\integrations\opencode\realityrode.py" setup
   ```

   **macOS and Linux**

   ```bash
   "$HOME/reality-rode/.venv/bin/python" "$HOME/reality-rode/integrations/opencode/realityrode.py" setup
   ```

   For another organization, put `--org=<organization>` before `setup`.
3. Add the `plugin` line it prints to your OpenCode settings. Use `opencode.json` in a project for that project only, or `~/.config/opencode/opencode.json` for every project. If there is a `plugin` list already, add the entry to it.
4. Start `opencode` in your project, send a message and run `/realityrode-check`. It must end with "RealityRode is active". If not, it names each problem and its fix.

The plugin also connects the RealityRode knowledge server. If your settings already have an entry named `realityrode-knowledge`, that one is used.

## Work as usual

- **Name a role to get it** at the start or later. Try "Start as the producer", "switch to QA" or "be the 3D character artist". Small typos are fine. [Organization Manager](organization-manager.md) can draft in chat even without a team assignment. Team proposals require an assigned project folder. Otherwise your first message chooses a role. Later messages keep it.
- **Roles that only read**, such as planner, reviewer and tester, cannot edit files.
- **Reading, plain test runs and RealityRode's own commands run without a question** in these roles. Tests run your project's code, and the record reports files that they change. For any other command, the model shows you the command and a code. Reply with only `allow <code>` if you expected it. For a tool from another server, this allows every call to that tool. This lasts until the task or role changes.
- **If a role has assigned paths**, edits to other files are stopped. Other shell commands can still write there, and the record reports it.
- **A finished task** is recorded by the model with its outcome, or with `/realityrode-complete`. A task that is never completed is saved later with an unknown outcome.
- **For a new task or another role**, ask for it. The session notes hold the commands.
- **Agents** that OpenCode starts get their own role and record. The plugin adds one agent for each role. Ask, for example, "Use rr-reviewer to check this change". They use the model of your session. To give one another model, set `agent.rr-reviewer.model` in your OpenCode settings.
- **A session that grows too large** gets a warning during the work, by default at 100,000 and 150,000 tokens. You and the model both see it. Compacting clears it.
- **Any model provider works.** The record names the one that the session started with.

## Update

Follow [the update steps](claude-code.md#update), then restart OpenCode. Repeat steps 2 and 3 only if you move the RealityRode folder or its Python program.

## Remove

Delete the entry from `plugin` in your OpenCode settings. Your session records stay in RealityRode's `data` folder.

Do this before you move or delete the RealityRode folder.

## Good to know

- **If RealityRode fails, edits and commands are stopped** and the model is told why. To work without it, remove the plugin.
- Token use is measured without extra setup, also for each agent. The counts stay in `opencode-usage` in the `data` folder. If your model provider sends no counts, the usage report shows them as unavailable. The report leaves the cost empty if it has no price for the model.
- Role instructions use some of your model usage in every request.
- Records stay on your computer. They hold the actions taken and the names of changed files, not your messages. They also hold the chat's Git branch and whether it is waiting for you, which the dashboard's [Projects page](ui-spec.md#needs-you) shows.
