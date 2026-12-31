---
name: repair
description: Repair the parts that measure token use for RealityRode, asking the user before each change.
disable-model-invocation: true
---

# Repair the token setup

1. Run this command. It only lists what is missing. In PowerShell, put `& ` in front of the command.

   ```bash
   "${user_config.python}" -I -B "${CLAUDE_PLUGIN_ROOT}/realityrode.py" "--checkout=${user_config.checkout}" "--org=${user_config.organization}" repair
   ```

2. Show the user each listed change in full, with the settings lines and the file. Ask about each one separately and wait for the answer. A request to repair everything is not an answer, because the user has not seen the changes yet.
3. For each change that the user agreed to, run the command again with `--apply` and its name, such as `--apply settings`. Leave out the others.
4. Report what each command printed, including a failure. If the settings changed, tell the user to start a new Claude Code session and run `/realityrode:check` there.

To stop the receiver and no longer start it by itself, run the command with `--stop` when the user asks for that.
