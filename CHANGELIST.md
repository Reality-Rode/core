## Summary

Let the owner keep live records in a folder outside every checkout, so that removing a worktree cannot delete them. Refs [#128](https://github.com/Reality-Rode/core/issues/128). This is off by default. Nothing moves until the owner previews and confirms a move for one checkout.

## Changes

- [`packages/pipeline/src/pipeline/records_location.py:L46-L101`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_location.py#L46-L101) finds the records folder through an ignored settings file in the checkout. It stops with an error if that file or the folder is damaged, or if the folder is missing or incomplete.
- [`packages/pipeline/src/pipeline/records_move.py:L118-L199`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L118-L199) refuses to move while sessions or managed runs are active, and previews a move.
- [`packages/pipeline/src/pipeline/records_move.py:L202-L378`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L202-L378) copies and checks every organization, then switches the checkout as the last step. The original stays. `use` connects another checkout to the same records.
- [`packages/pipeline/src/pipeline/records_move.py:L405-L497`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L405-L497) removes the original only after a separate confirmation. It refuses if an original file changed, or if a moved file is gone or looks damaged.
- [`packages/pipeline/src/pipeline/records_move.py:L500-L514`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L500-L514) reports where the records are, late writes to the original, and moved records that are no longer in use.
- [`packages/pipeline/src/pipeline/orgs.py:L122`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/orgs.py#L122), [`packages/pipeline/src/pipeline/session_hook.py:L903`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/session_hook.py#L903), [`packages/pipeline/src/pipeline/review_events.py:L71`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/review_events.py#L71), [`packages/pipeline/src/pipeline/review_cases.py:L60`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/review_cases.py#L60), [`packages/pipeline/src/pipeline/outcomes.py:L95`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/outcomes.py#L95) and [`packages/pipeline/src/pipeline/authoring.py:L855`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/authoring.py#L855) stop programs that started before a move from writing to the original.
- [`packages/pipeline/src/pipeline/claude_receiver.py:L75`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/claude_receiver.py#L75) makes a running token use receiver look up the folder for each request.
- [`packages/pipeline/src/pipeline/organization_pack.py:L837`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/organization_pack.py#L837) leaves an interrupted import to the checkout that started it, because checkouts can share records.
- [`packages/pipeline/src/pipeline/record_backup.py:L128`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/record_backup.py#L128) refuses a backup folder inside the records folder.
- [`dashboard/server/liveDataPlugin.ts:L430`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/dashboard/server/liveDataPlugin.ts#L430) makes a running dashboard follow the setting.
- [`packages/pipeline/src/pipeline/showcase.py:L186`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/showcase.py#L186), [`dashboard/server/showcasePlugin.ts:L192`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/dashboard/server/showcasePlugin.ts#L192) and [`packages/pipeline/src/pipeline/records_move.py:L301`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/records_move.py#L301) make saved images and video follow the records: pins and older versions move, the dashboard reads them at the new location, and a records folder's own files can't be shared.
- [`packages/pipeline/src/pipeline/record_backup.py:L391`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/src/pipeline/record_backup.py#L391) ends the wait for a held lock at its time limit on every system. On Linux and macOS, a move, backup or preview could wait without end.
- [`packages/pipeline/tests/test_records_move.py:L1-L755`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/tests/test_records_move.py#L1-L755) and [`packages/pipeline/tests/test_records_location.py:L1-L130`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/packages/pipeline/tests/test_records_location.py#L1-L130) cover the cases below with synthetic records.
- [`docs/records-location.md:L1-L70`](https://github.com/Reality-Rode/core/blob/feat/records-location-128/docs/records-location.md#L1-L70) explains the move, keeping the setting, going back and recovery.

## Why

Git ignores live records, and `git worktree remove` deletes them without a warning. [Backups](https://github.com/Reality-Rode/core/pull/131) make that recoverable. This prevents it.

## Subsystem Impact

Every part that reads or writes live records now asks one function for the folder: the harness, Claude Code hooks, Studio, dashboard, knowledge server and backups. Without the settings file they use the same folders as before.

## Verification

On Windows with Python 3.13.11, with synthetic records only:

- Full Python test suite: 3,162 passed, 12 skipped, 3 failed. One failure was a memory error on a busy computer, and that test file passed when run alone. Two tests that start Claude Code failed because the run's temporary folder was inside Claude Code's own temporary folder. They fail there on `main` too, and passed from an ordinary folder.
- That run left out `test_showcase.py`, because Pillow was not installed. GitHub's checks run it.
- After the last updates from `main`, the 388 tests for the move, the records location and the Claude Code hooks passed.
- The full suite ran before the fix for waiting on locks. After that fix, the 179 tests for moves, backups, organizations and session locks passed. GitHub's checks run the full suite on the final code.
- The move tests cover a failure at every step, sessions that write during the copy, writers that were waiting during the switch, saved previews, a missing or damaged folder, damaged copies, a lost setting, a second checkout, another drive, and a changed or missing original.
- All 306 dashboard tests and the type check passed.

An independent review, repeated after each round of fixes, found three blocking problems and several smaller ones. All are fixed, and the last review found nothing blocking.

Not run: a move of a real organization's records.
