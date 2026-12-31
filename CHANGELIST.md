## Summary

RealityRode now notices the end of a Grok Build session sooner. On a slow Windows computer it could miss it, and the session's work was then recorded up to a day late.

## Changes

- [`packages/pipeline/src/pipeline/session_end.py:L11`](https://github.com/Reality-Rode/core/blob/fix/grok-session-end/packages/pipeline/src/pipeline/session_end.py#L11) marks a session as ended and imports almost nothing. The Claude Code adapter uses it too, with no change in what it does.
- [`integrations/grok/realityrode.py:L32`](https://github.com/Reality-Rode/core/blob/fix/grok-session-end/integrations/grok/realityrode.py#L32) sets that mark before it loads the adapter. If it can't, the adapter handles the event as before.

## Why

Grok Build stops a plugin's session-end hook after 1.5 seconds, whatever limit the plugin asks for. The hook loaded the whole adapter first. If that took too long, the session was never marked as ended, and the next session did not record its work. The work stayed saved and was recorded only after a day without activity.

This most likely explains one failed run of the Grok Build tests on Windows. They run about ten times slower there than on Linux.

## Subsystem Impact

- Only the end of a Grok Build session changes. Roles, edit checks and records stay the same.
- A computer that needs more than 1.5 seconds just to start Python can still miss the end. The work is then recorded after a day, as before.
- Existing plugins need no new setup.

## Verification

- With Grok Build 1.0.122 on Linux and an adapter slowed by 1.6 seconds, the old hook left no mark and no record. The new one left both.
- The hook takes about 30 ms instead of 90 ms on Linux.
- A new test marks the end in a copy that has no adapter at all.
