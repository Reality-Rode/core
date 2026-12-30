## Summary

RealityRode can be installed in Claude Code as a plugin, with a health check that shows whether it really works.

## Changes

- `integrations/claude-code/` packages the session hooks, the edit checks, the knowledge server and five skills. Its settings hold the Python program, the checkout and the organization, so no personal path is saved in the repository.
- `realityrode.py setup` prints the installation commands and changes nothing. The guide covers installing, updating and removing.
- `/realityrode:check` runs the new `claude_doctor.py`. It reports the Claude Code version, plugin, folder trust, interpreter, harness revision, organization, knowledge server and the last hook that ran. Good settings without a hook that ran are not a pass.
- `claude_hook.py` adds a `handoff` command. It records the current role's work, moves to the next role and sets its assigned paths. It never runs a workflow's completion action. After the last role, edits stop until a new task starts.
- CI validates the plugin with Claude Code's strict check.

## Verification

- Unit tests cover the plugin files, launcher, health check and handoffs.
- Tests with the real Claude Code CLI, offline and from a path with spaces, install, use, update and remove the plugin. Session records stay, and the user's own hook and server are unchanged.
- Missing settings block edits and say why.
