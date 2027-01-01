---
name: check
description: Check that RealityRode really works in this Claude Code session, and explain how to fix it if not.
---

# Check RealityRode

Run this command. In PowerShell, put `& ` in front of the command.

```bash
"${user_config.python}" -I -B "${CLAUDE_PLUGIN_ROOT}/realityrode.py" "--checkout=${user_config.checkout}" "--org=${user_config.organization}" doctor --session "${CLAUDE_SESSION_ID}"
```

Report each line that starts with `FAIL` or `WARN` and its fix. `WARN` means that RealityRode works but an optional part, such as measuring token use, does not. Say then that nothing is broken and no repair is needed. Do not change settings or start a program for it unless the user asks. If they want token use measured, they can run `/realityrode:repair`. `NOTE` lines need no action. Say that RealityRode works only if the command printed "RealityRode is active". Settings that look right are not proof.

If the command could not start, the Python program in the plugin settings is wrong. The user can correct it with `/plugin configure realityrode`.
