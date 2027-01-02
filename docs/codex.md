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

- **Name a role to get it** at the start or later. Try "Start as the producer", "switch to QA" or "be the 3D character artist". Small typos are fine. [Organization Manager](organization-manager.md) can draft in chat even without a team assignment. Team proposals require an assigned project folder. Otherwise your first message chooses a role. Later messages keep it.
- **Roles that only read**, such as planner, reviewer and tester, cannot edit files.
- **Reading, plain test runs and RealityRode's own commands run without a question** in these roles. Tests run your project's code, and the record reports files that they change. When RealityRode asks for approval, it shows the requested action and an exact reply you can send in chat. Approval covers the requested call until the task or role changes. See [Codex approvals](codex-approvals.md).
- In a game project, a chat with a role that may edit files asks you which folders it may edit before its first edit. It asks again for each new task and for more folders. An unattended chat stops there until you answer.
- **If a role has assigned paths**, patches to other files are stopped. Other shell commands can still write there, and the record reports it.
- **A finished task** is recorded by Codex with its outcome, or with `$realityrode:complete`. Codex may ask you to allow the command, because it saves outside your project. If a chat ends or goes quiet for a day with an unfinished task, another chat saves it with an unknown outcome after one of its replies.
- **For a new task**, ask Codex.
- **To keep or send a chat**, ask Codex to copy it into a log. It saves your messages and its replies as one Markdown file in the RealityRode records, without tool output. Known forms of secrets are removed, but read the file before you send it.
- **Agents** that Codex starts get their own role and record. In a game project, an agent without its own role takes the chat's role. An agent may edit the chat's folders if its role allows that. See [role agents](#role-agents) to choose the role by name.
- **A session that grows too large** gets a warning during the work, by default at 100,000 and 150,000 tokens. You and Codex both see it. Compacting clears it.

## Handoffs

After checking the work, ask Codex to hand off to the next role. The handoff command in its session notes records the current role and returns a brief for the next named agent. The host has to start the agent. Hooks cannot open a new top-level chat, and RealityRode cannot guarantee a clean context for Codex helpers. Give the agent only the brief and any missing task details. Leave its edits to it. Send follow-ups to the same agent.

The agent receives its own session, role pack and record in the same workflow run. The coordinator can use its handoff command again after the agent finishes. If the role has no installed agent, the command says so and returns the pack in place. A role change after delivery appears in `role_changes` in the session and its next run record.

A chat introduction can describe future work without assigning it. Give the first concrete task when you are ready. Asking for a plan or an explanation can keep the chat read-only even when the request describes a code change.

On a follow-up, the coordinator can use the native controls to contact workers on the same task. A worker can send a message, list agents or wait. Only the parent manages workers. Start a fresh worker if the parent has moved to a new task or the worker has a fixed role that differs from the one you need. Wider edit access still requires approval.

After upgrading, a worker started by an older plugin may have no record of which parent task started it. Save its findings and start a fresh worker for any remaining edits. The new worker can use the same assigned branch and checkout once the old worker stops.

Manual `session_hook handoff` still advances in place. Its JSON includes `brief`. Both commands accept `--acceptance` for checks to pass on with this handoff.

## Role agents

You can give a project one Codex agent for each role, such as `rr-reviewer`, with the role's suggested model. Run the command from step 2 of the install, but replace `setup` with `agents --project "<your project folder>"`. It shows what it would write. Add `--write` to save the files.

The files go to `.codex/agents` in the project. Codex reads them only in a project you trust. Then ask, for example, "Use rr-reviewer to check this change". After a RealityRode update, run the command again.

The plugin must be installed, because an agent file can't remove Codex's edit tools. The plugin gives the agent its role's rules and stops its edits.

## Update

Follow [the update steps](claude-code.md#update). **To use longer roles, repeat steps 2 to 4 of [Install](#install).** Codex keeps its own copy of the plugin, so close your Codex sessions, run setup again and install the updated plugin. Codex then skips all RealityRode hooks until you trust them again. During that time, RealityRode checks and records nothing.

Trust the hooks again, then start a new Codex session. Repeat these steps whenever the release notes mention the Codex plugin.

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
