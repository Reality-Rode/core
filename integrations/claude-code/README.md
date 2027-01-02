# RealityRode for Claude Code

This plugin runs RealityRode in Claude Code without manual commands. It works from your RealityRode checkout, so keep that folder.

- **Hooks** admit each session, tell Claude its role, stop edits the role does not allow and record the result.
- **Waiting chats** show on the dashboard's Projects page when Claude asks for permission or has a question for you.
- **Knowledge server** gives Claude your organization's roles, policies and workflows.
- **Agents** run one role each, on that role's Claude model.
- **Skills** start a task, hand it to the next role, complete it and check the connection.

The checks guide a cooperative agent. They are not a security sandbox. Review work as you normally would.

## Before you start

You need Claude Code 2.1.295 or later, Git, and Python 3.12 or later with the RealityRode packages installed. The [main guide](../../README.md) covers the packages.

## Projects that start sessions by hand

Use the [manual session gate](../../docs/claude-code.md#manual-session-gate) instead of installing the plugin. From the checkout root, replace `demo` with your organization ID and run

```shell
python -I -B integrations/claude-code/realityrode.py --org=demo gate setup
```

Merge all five hook groups into the project's `.claude/settings.json`. Setup writes nothing. Run the admission command on its own with a new, unique session ID and `--feature`. The gate suggests the chat's last feature for both the chat and its subagents. Choose another name or ID if needed. For review work, add `--reviews "<reviewed session>"`.

If an open session lacks a feature, run the suggested `session features` and `session feature` commands separately to list and assign one. Add `--new-feature` to `admit` or `feature` to start a new one. Edit tools can write scratch files outside the project and its linked Git worktrees. Shell writes require an open session with a feature even outside those folders.

After a change by the chat, `Stop` pauses once per admission to offer a `record` command. A subagent can read without a session. To change the project, it needs its own session with a feature. `SubagentStop` offers it the `record` command for that session. Give the launcher comma-separated action names such as `--actions 'edit_file,run_tests'`. Claude can stop again to leave unfinished work open. After `record`, another change requires a new `admit`. The gate leaves role selection, admission and recording to the chat and does not enforce role limits. It cannot cover chats started in another folder or changes made without Claude Code's own tools.

## Install

Put quotes around a path that has spaces. In PowerShell, also put `& ` in front of a command that starts with a quote.

1. In your project's folder, print the commands for this computer. Use the Python program that has the RealityRode packages, and the path to your checkout:

   ```bash
   <python> <checkout>/integrations/claude-code/realityrode.py setup
   ```

2. Read the commands, then run them in the same folder. They turn the plugin on for you in this project only. Claude Code saves the plugin's location and settings in your personal settings file.
3. Start `claude` in the folder and accept the trust question.
4. Run `/realityrode:check`. It must end with "RealityRode is active".

Repeat this in each project. The settings are shared: every project uses the same Python program, checkout and organization.

If you already set up the RealityRode knowledge server or hooks by hand, remove those entries. Otherwise Claude Code runs both.

## Use

| Skill | Purpose |
| --- | --- |
| `/realityrode:start` | Begin an unrelated task, or choose a role |
| `/realityrode:handoff` | Pass the work to the next role |
| `/realityrode:complete` | Record the outcome and its evidence |
| `/realityrode:check` | Test the connection |
| `/realityrode:repair` | Repair the token setup, asking before each change |
| `/realityrode:workflow` | Preview and run a managed workflow |

You do not need `start` for a normal task. The first message admits the session, and the first one that asks for something chooses its role.

### What the dashboard shows

The plugin saves the chat's title and Git branch, and what the chat is waiting for, such as a permission prompt. It never saves the prompt or question itself. See [Needs you](../../docs/ui-spec.md#needs-you).

At the start of a chat Claude also learns these commands. It runs them itself:

| Command | Purpose |
| --- | --- |
| `complete ... --name fix-login-page` | Finish the task and call it "Fix login page" |
| `waiting` | Show that a reply ends with a question for you |
| `share` | Show a picture, video or HTML page on the [Projects page](../../docs/showcase.md) |

In a game project, a chat with a role that may edit files asks you which folders it may edit before its first edit. It asks again for each new task and for more folders. An unattended chat stops there until you answer.

RealityRode does not ask you before a read-only role runs `waiting`, `complete`, `share` or `save-chat`.

### Agents

Ask Claude to use an agent by name, such as `realityrode:rr-reviewer`. There is one for each default role. An agent starts with a fresh context, gets the current instructions for its role and leaves its own record in the same workflow. Agents of roles that may not edit do not have the editing tools.

For your organization's roles, see what would be created, then add `--write`:

```bash
<python> <checkout>/integrations/claude-code/realityrode.py --org=<organization> agents --project .
```

The files go to `.claude/agents` in the project, and their names have no `realityrode:` in front. Each holds the role's first sentence and its output rules, so check that you may share those before you commit the files. Run the command again after a role changes. It replaces any edits you made to the generated files. Policy changes need no new files.

After `/realityrode:handoff`, the coordinating chat asks the host to start the named agent with the returned brief. The hook cannot open a new top-level chat. The agent gets its own pack and record for the next step in the same run. Leave edits to that agent and keep follow-ups there. Include known checks with `--acceptance`. If no agent exists, the command returns the next pack in place and records the role change in the session and its next run.

These agents get their role when another session starts them. If you start one directly with `claude --agent`, RealityRode chooses the role from your first message instead.

## Fix problems

`/realityrode:check` names each problem and its fix. A `WARN` line is about an optional part, such as [token use](../../docs/claude-usage.md). RealityRode works without it. If Claude Code itself does not load the plugin, run the same check in a terminal in your project's folder:

```bash
<python> <checkout>/integrations/claude-code/realityrode.py --org=<organization> doctor
```

- **The folder is not trusted.** Run `claude` there without `-p` and accept the trust question.
- **Every edit is refused.** A setting is missing or wrong. Run `/plugin configure realityrode@realityrode-local`.
- **The knowledge server is missing.** The Python program in the settings lacks the RealityRode packages.

## Update

Update the checkout with Git, then start a new Claude Code session. Claude Code reads the plugin from the checkout, so there is nothing to download.

## Remove

Run these in the project's folder:

```bash
claude plugin uninstall realityrode@realityrode-local --scope local
claude plugin marketplace remove realityrode-local
```

The second command removes the plugin's source for every project, so skip it while another project uses the plugin. Your session records stay in the checkout's `data` folder. Your own hooks and servers are not changed.
