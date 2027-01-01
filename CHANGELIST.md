## Summary

A reviewer, planner or tester in Codex can now read files the way Codex usually does. Before, RealityRode refused commands such as `Get-Content file | Select-Object -First 80`, `sed -n '1,80p' file` and `find . -name '*.py'`, and the user had to answer `allow <code>` for each one.

## Changes

- `claude_hook.py` accepts more PowerShell commands that only select, sort, measure or show what another command read.
- `sed` passes only as `sed -n` with plain line numbers and file names. `find` passes only with tests for name, path, type and depth.
- An option hidden behind a comma or a caret, such as `a,-i`, is refused for every reading command. PowerShell would pass it on as an option of its own.
- Everything else still goes to the user, including `sed -i`, `find -delete`, `find -exec`, `Out-File` and unquoted patterns that could turn into an option.

## Why

Codex has no separate tool for reading a file, so it reads through the shell. In a role that only reads, most of its first steps were stopped.

## Subsystem Impact

The check before a tool call, for roles without edit rights. Claude Code, Codex, OpenCode and Grok Build share it. Roles that may edit work as before.

Not changed: tests, `git -C`, variables and multi-line commands still need permission in these roles.
