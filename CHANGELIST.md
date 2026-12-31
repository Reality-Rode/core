## Summary

`/realityrode:check` now says whether token use is measured and names each missing part with its fix. It changes nothing.

## Changes

- A new `Token use` line checks the telemetry settings in the personal Claude Code settings, the receiver, the organization it saves to and whether the current session was saved.
- A new `WARN` result means that RealityRode works but an optional part does not. It never makes the check fail.
- A session admitted by hand with `--claude-session` passes without the plugin. The check says that no hook checks its edits.
- The receiver answers one local request with an ID of its data folder. The ID does not contain the path. Web pages are refused.
- The check skill reports `WARN` lines and does not repair anything unless the user asks.

## Verification

- Tests cover missing and broken settings, a stopped receiver, another organization's receiver, an unknown program on the port, telemetry that goes elsewhere and a measured session.
- A receiver started before this change must be restarted once.
