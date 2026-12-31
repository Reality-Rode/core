## Summary

Let the owner keep live records in a folder outside every checkout, so that removing a worktree cannot delete them. Refs [#128](https://github.com/Reality-Rode/core/issues/128). This is off by default. Nothing moves until the owner previews and confirms a move for one checkout.

## Changes

- [`packages/pipeline/src/pipeline/records_location.py:L46-L95`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_location.py#L46-L95) finds the records folder through an ignored settings file in the checkout. It stops with an error if that file or the folder is missing, damaged or incomplete, and never starts an empty history.
- [`packages/pipeline/src/pipeline/records_move.py:L122-L189`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L122-L189) refuses to move while sessions or managed runs are active, and previews a move.
- [`packages/pipeline/src/pipeline/records_move.py:L192-L359`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L192-L359) copies and checks every organization, then switches the checkout as the last step. The original stays.
- [`packages/pipeline/src/pipeline/records_move.py:L362-L432`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L362-L432) removes the original only after a separate confirmation, and refuses if any original file changed.
- [`packages/pipeline/src/pipeline/orgs.py:L116`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/orgs.py#L116) and [`packages/pipeline/src/pipeline/session_hook.py:L895`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/session_hook.py#L895) stop programs that started before a move from writing to the original.
- [`packages/pipeline/src/pipeline/claude_receiver.py:L73`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/claude_receiver.py#L73) makes a running token use receiver follow a move.
- [`packages/pipeline/src/pipeline/record_backup.py:L75`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/record_backup.py#L75) backs up moved records from their new place.
- [`dashboard/server/liveDataPlugin.ts:L431`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/dashboard/server/liveDataPlugin.ts#L431) makes a running dashboard follow the setting.
- [`packages/pipeline/tests/test_records_move.py:L1-L480`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/tests/test_records_move.py#L1-L480) and [`packages/pipeline/tests/test_records_location.py:L1-L130`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/tests/test_records_location.py#L1-L130) cover the cases below with synthetic records.
- [`docs/records-location.md:L1-L66`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/docs/records-location.md#L1-L66) explains the move, going back and recovery.

## Why

Git ignores live records, and `git worktree remove` deletes them without a warning. [Backups](https://github.com/Reality-Rode/core/pull/131) make that recoverable. This prevents it.

## Subsystem Impact

Every part that reads or writes live records now asks one function for the folder: the harness, Claude Code hooks, Studio, dashboard, knowledge server and backups. Without the settings file they use the same folders as before.

## Verification

On Windows with Python 3.13.11, with synthetic records only:

- Move, location, backup, Claude Code hook, token use and project board tests pass. They cover a failure at every step of a move, sessions that write during the copy, writers that were waiting during the switch, a missing or damaged folder, a second checkout, another drive, and a changed or missing original.
- Dashboard server tests for live data and the project board: 27 passed.

Two earlier independent reviews found problems, and this version fixes them. **The latest fixes are still being reviewed, so this stays a draft.**

Not run: Linux (CI covers it), or a move of a real organization's records.
