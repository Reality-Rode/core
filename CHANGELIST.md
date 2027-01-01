## Summary

The Codex setup now covers the desktop app, and its check no longer waits for every plugin marketplace.

## Changes

- The guide, the setup and the check say where to trust the hooks in the desktop app: **Settings > Hooks**.
- The check lists only RealityRode's own marketplace. On one Windows computer, `codex plugin list --json` without that limit did not answer within 60 seconds, so the check could not tell if the plugin was installed.
- RealityRode tells a session not to run `session_hook admit` or `record`, even if an `AGENTS.md` file asks for it. The guide says to remove such lines.

## Why

Instructions written before the plugin existed still ask for the manual commands. Following both gives one task two sessions and two records.

## Subsystem Impact

Codex setup, its check and the guide. The sentence about manual commands is shared with Claude Code, OpenCode and Grok Build.
