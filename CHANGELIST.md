## Summary

A short Grok Build run on Windows now records the work of the session before it. Until now it sometimes left that work for a later session.

## Changes

- [`packages/pipeline/src/pipeline/grok_hook.py:L131`](https://github.com/Reality-Rode/core/blob/fix/grok-late-record/packages/pipeline/src/pipeline/grok_hook.py#L131) records earlier sessions with a new session's first prompt, no longer when it starts. A resumed session still does it when it starts.
- [`packages/pipeline/src/pipeline/orgs.py:L120`](https://github.com/Reality-Rode/core/blob/fix/grok-late-record/packages/pipeline/src/pipeline/orgs.py#L120) looks at a taken lock every 20 ms on Windows, no longer once a second. It still gives up after ten seconds.

## Why

Grok Build runs its start hook and its first prompt hook at the same time, and both need the same lock. If the start hook came second, it waited a whole second or more on Windows. Grok Build does not wait for the start hook, so a short run could end before that hook had recorded the earlier session.

This made `test_a_session_is_admitted_and_recorded_without_manual_commands` fail at times on Windows. In timed runs on Windows, 19 of 56 failed this way. The mark that the earlier session had ended was there every time, so [#221](https://github.com/Reality-Rode/core/pull/221) did not fix this failure.

## Subsystem Impact

- The first prompt of a new Grok Build session takes a little longer when there is earlier work to record. The limit of five seconds for starting such records stays.
- The faster lock check applies to every part that uses this lock on Windows. Linux and macOS don't change.
- Nothing is recorded twice, and no work was lost before.

## Verification

- New tests check that the first prompt records the earlier session, that a resumed session still does it, and that a waiting hook continues soon after the lock is free.
- The tests for all four adapters, organizations and backups pass on Linux, with the real Grok Build 1.0.122.
- The same steps passed in all 56 timed runs on Windows with this change.
- The failing test itself is unchanged.
