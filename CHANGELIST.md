## Summary

`/realityrode:repair` repairs the token setup of Claude Code and asks before each change.

## Changes

- `repair` lists missing telemetry settings, a stopped receiver and whether the receiver may start by itself. In a terminal it asks about each one. Anywhere else it changes nothing until `--apply` names a change.
- Settings get only the missing lines, and the old file is kept. Telemetry that goes somewhere else and values the user already set are left alone.
- The receiver can run in the background. If the owner agreed, admitting a Claude Code session starts it again when it is not running. This also works for sessions admitted by hand.
- `repair --stop` stops the receiver and withdraws that permission.
- The receiver accepts a local request to stop. Web pages are refused.

## Verification

- Tests cover the list without changes, each agreed change, a refused change, kept settings, telemetry that goes elsewhere, another organization's receiver, a restart on admission and stopping. CI also runs them on Windows.
