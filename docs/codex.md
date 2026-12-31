# Use RealityRode with Codex

RealityRode gives each Codex session a role with rules and keeps a record of the work. You run no RealityRode commands for this.

**It does not stop edits yet.** An edit that the role does not allow goes through and is reported when the task is recorded.

It was tested offline with Codex 0.180.0 on Linux and Windows, with scripted replies instead of a real model. It has not been tested on a Mac.

## Install

1. Follow sections 1 and 2 of the [Claude Code guide](claude-code.md#1-check-what-you-need), but install [Codex](https://github.com/openai/codex) instead of Claude Code.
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
4. Start `codex` in your project. Run `/hooks`, review the RealityRode hooks and trust them. **Codex skips them until you do.**
5. Send a message, then ask Codex to use `$realityrode:check`. It must end with "RealityRode is active". If not, it names each problem and its fix.

Codex turns the plugin on for every project. To choose projects instead, set `enabled = false` under `[plugins."realityrode@realityrode-local"]` in `~/.codex/config.toml`. Then add this to `.codex/config.toml` in each project you want:

```toml
[plugins."realityrode@realityrode-local"]
enabled = true
```

If you set up the RealityRode knowledge server by hand, remove that entry. The plugin has its own.

## Work as usual

- **Your first message chooses a role**, and Codex is told its rules. Later messages keep the role.
- **A finished task** is recorded by Codex with its outcome, or with `$realityrode:complete`. Codex may ask you to allow the command, because it saves outside your project. A task that is never completed is saved later with an unknown outcome.
- **For a new task or another role**, ask Codex. Its session notes hold the commands.
- **Agents** that Codex starts get their own role and record.
- **A session that grows too large** shows you a notice once, with what to do.

## Update

Run `git pull` in the RealityRode folder, repeat the `pip install` command and start a new Codex session. If the release notes mention the Codex plugin, also repeat steps 2 to 4. Codex keeps its own copy of the plugin's files.

## Remove

```bash
codex plugin remove realityrode@realityrode-local
codex plugin marketplace remove realityrode-local
```

Your session records stay in the `data` folder.

## Good to know

- Token use appears in the usage report only for sessions inside the RealityRode folder. For other projects it shows as unavailable.
- Role instructions use some of your Codex usage in every session.
- Records stay on your computer. They hold the actions taken and the names of changed files, not your messages. The name of a new task is the short summary Codex gives it.
