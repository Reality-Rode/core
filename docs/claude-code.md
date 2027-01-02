# Use RealityRode with Claude Code

RealityRode gives each Claude Code session a role with rules, stops edits that the role does not allow and keeps a record of the work. This guide takes you from nothing to a first session.

Automated tests run on Windows and Linux. It has not been tested on a Mac.

## 1. Check what you need

- [Claude Code](https://code.claude.com/docs/en/setup) 2.1.295 or later, signed in with your own account. Check with `claude --version`.
- [Git](https://git-scm.com/downloads).
- [Python](https://www.python.org/downloads/) 3.12 or later.
- For the dashboard only: [Node.js](https://nodejs.org) 22.

## 2. Install RealityRode once

Choose a folder to keep. The plugin runs from it, and your records are saved in it. The `git checkout` line selects the [latest release](https://github.com/Reality-Rode/core/releases/latest).

**Windows (PowerShell)**

```powershell
git clone https://github.com/Reality-Rode/core.git "$HOME\reality-rode"
cd "$HOME\reality-rode"
git checkout --quiet (git tag --list 'v*' --sort=-v:refname | Where-Object { $_ -notmatch '-' } | Select-Object -First 1)
python -m venv .venv
.venv\Scripts\pip.exe install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
```

**macOS and Linux**

```bash
git clone https://github.com/Reality-Rode/core.git "$HOME/reality-rode"
cd "$HOME/reality-rode"
git checkout --quiet "$(git tag --list 'v*' --sort=-v:refname | grep -v -e - | head -n 1)"
python3 -m venv .venv
.venv/bin/pip install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
```

The last command can take a few minutes.

## 3. Turn it on for a project

If you start sessions by hand, use the [manual session gate](#manual-session-gate) instead of installing the plugin. For automatic sessions, follow the steps below.

1. Open a terminal in your project's folder and print the install commands. This changes nothing yet.

   **Windows (PowerShell)**

   ```powershell
   & "$HOME\reality-rode\.venv\Scripts\python.exe" "$HOME\reality-rode\integrations\claude-code\realityrode.py" setup
   ```

   **macOS and Linux**

   ```bash
   "$HOME/reality-rode/.venv/bin/python" "$HOME/reality-rode/integrations/claude-code/realityrode.py" setup
   ```

2. Run the two `claude plugin` commands it prints, in the same folder.
3. Start `claude` there and accept the trust question.
4. Type `/realityrode:check`. **It must end with "RealityRode is active".** If not, it names each problem and its fix.

Repeat this section for each project.

## 4. Work as usual

Type your task. The first message that asks for something chooses a role, such as implementer or reviewer, and Claude is told its rules. Name a role to get it, at the start or later, such as "Start as the reviewer". Until then, after a check or a greeting, the chat has the workflow's first role and its limits. To get a role that may edit files later in the chat, start your message with the change, such as "Fix the total function". You run no RealityRode commands for this.

- **Roles that only read**, such as planner, reviewer and tester, cannot edit files. RealityRode asks you before they run a command that could change something. Allow it if you expected it. Plain test runs need no question. Tests run your project's code, and the record reports files that they change.
- In a game project, a chat with a role that may edit files asks you which folders it may edit before its first edit. It asks again for each new task and for more folders. An unattended chat stops there until you answer.
- **A refused edit** names the rule that stopped it. Ask Claude to change the role and allow the command, or use `/realityrode:start` to begin a new task.
- **A finished task** is recorded by Claude with its outcome. To do it yourself, use `/realityrode:complete`. If a chat ends or goes quiet for a day with an unfinished task, another chat saves it with an unknown outcome after one of its replies.
- **Another role** can take over with `/realityrode:handoff`, or ask Claude to use an agent such as `realityrode:rr-reviewer`. In a game project, an agent without its own role takes the chat's role. An agent may edit the chat's folders if its role allows that.

The [plugin guide](../integrations/claude-code/README.md) explains every command, agents for your own roles and common problems.

### Name a feature

When you start a session by hand, use `--feature` to group its work on the Projects page. Add `--new-feature` the first time.

```bash
python -m pipeline.session_hook admit --session settler-1 --task "Plan the character" --feature "Settler character" --new-feature
```

Later sessions can use the same name or ID. Run `python -m pipeline.session_hook features` to find an ID. If a hook started the chat, Claude can run the `feature --session <key> --name "<name or id>"` command in its session notes once at the start, adding `--new` to create a feature.

## 5. Optional extras

| Extra | Guide |
| --- | --- |
| See your sessions in the dashboard | [Dashboard](../dashboard/README.md) |
| Measure token use and get a warning when a session grows large | [Token use](claude-usage.md) |
| Draft roles, policies and workflows with Claude in Studio | [Studio connections](studio-connections.md) |

## Manual session gate

For projects that use `admit --claude-session`, run this with the Python environment that has RealityRode installed. Replace `demo` with your organization ID.

```shell
python -I -B -m pipeline.session_gate --org demo setup
```

For a source checkout, run `python -I -B integrations/claude-code/realityrode.py --org=demo gate setup` from the checkout root. Both commands only print JSON. Merge the five hook groups into the project's `.claude/settings.json`, preserving existing hooks. If upgrading, include the new `SubagentStop` group. Check the absolute paths before sharing the file. Start Claude Code in the project folder.

Claude gets an admission command at the start of the chat, on prompts and when a change is blocked. Choose a new, unique session ID because a used ID stays linked to its first chat. Fill in the task and assigned paths. Run the command on its own. The gate refuses chained commands before admission. A subagent can read without a session. To change the project, it needs its own session with a feature. Use the suggested `--claude-session=<chat>/<agent>` value.

When a manual `handoff` changes roles, give the brief to a fresh helper. No named agent is needed. Only the helper given the brief should use the matching claim command in the gate's refusal. Other helpers use the ordinary admission command on the last line. Without the gate, replace `<AGENT_ID>` in the returned command with the helper's actual ID.

After the helper records its turn, continue with `handoff --session <child-session> --text "..."`. Use `--in-place` to stay in the current session.

In Studio projects, use `handoff --session <ticket> --to-role <role> --text "..."` for a fresh helper in the same checkout. Give it only the brief and send follow-ups to that helper. The original ticket keeps its role, so `--in-place` is unavailable. Record the sender before handing off to a tester or reviewer. Reviews start without edit paths unless you supply `--assigned-paths`.

Changes require an open session with a feature. The suggested `admit` command uses the chat's last feature ID, including for subagents. Name another feature if the work belongs elsewhere. Run `python -m pipeline.session_hook features --org demo` to list choices, or add `--new-feature` with a new name. For review work, add `--reviews "<reviewed session>"` and use the author's feature.

If the session already exists without a feature, the gate gives you two commands. Run the first to list features, then fill in the name or ID in the second to assign it to the open session. Run each command separately.

Recognized reads and standalone session commands pass. Edit tools can also change scratch files when every target is outside the project and its linked Git worktrees. A shell command that writes files requires a session even if it writes only outside the project.

The gate also accepts one literal input for `method` or `lesson`. In PowerShell, pipe a single-quoted string or single-quoted here-string to the command. In Bash or Monitor, pipe one quoted literal with `echo` or `printf '%s'`, or use a quoted here-document with the closing marker on the last line.

After the gate allows a change under the chat's session, `Stop` pauses once per admission and gives Claude a `record` command. `SubagentStop` does the same for a subagent's own session. For finished work, supply comma-separated action names such as `--actions 'edit_file,run_tests'` and choose `passed`, `failed` or `unknown`. Use the suggested `realityrode.py session record` command. The launcher splits the names before passing them to the harness, avoiding lost quotes in Windows PowerShell 5.1. The command uses the last shell that made a change and includes `--shell-ran` if applicable.

If work is unfinished or waiting for an answer, Claude can stop again and leave the session open. After `record`, run `admit` again before making another change.

The gate never selects a role, admits a session, enforces role limits or records work. It does not cover chats started in another folder or changes made without Claude Code's own tools.

## Update

Run these in the RealityRode folder to move to the latest release.

**Windows (PowerShell)**

```powershell
git fetch --tags
git checkout --quiet (git tag --list 'v*' --sort=-v:refname | Where-Object { $_ -notmatch '-' } | Select-Object -First 1)
```

**macOS and Linux**

```bash
git fetch --tags
git checkout --quiet "$(git tag --list 'v*' --sort=-v:refname | grep -v -e - | head -n 1)"
```

Then repeat the `pip install` command from section 2 and start a new Claude Code session.

**If you installed from `main`**, your copy may be newer than the latest release, and these commands would move it back. Run `git branch --show-current`. If it prints `main`, keep using `git pull` until the next release, then switch.

## Remove

1. In each project, run `claude plugin uninstall realityrode@realityrode-local --scope local`.
2. After the last project, run `claude plugin marketplace remove realityrode-local`.
3. Delete the RealityRode folder. **This also deletes your session records**, which are in its `data` folder.

## Good to know

- The checks guide a cooperative agent. They are not a security sandbox, and shell commands that write files are only checked afterwards. Review the work as you normally would.
- Role instructions use some of your Claude tokens in every session.
- Records stay on your computer. They include a short task name, the actions taken and the names of changed files. They also include the chat's title, its Git branch and whether it is waiting for you, which the dashboard's Projects page shows. Your messages are not saved.
