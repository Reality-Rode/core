## Summary

Back up one organization's live records and definitions to a folder outside every checkout, and restore them to a new folder. Refs [#128](https://github.com/Reality-Rode/core/issues/128). Keeping live records outside the checkout follows in a second pull request.

## Changes

- [`packages/pipeline/src/pipeline/record_backup.py:L138-L285`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L138-L285) copies files without following links, uses SQLite's backup API, and takes the session and run log locks for one file at a time.
- [`packages/pipeline/src/pipeline/record_backup.py:L286-L421`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L286-L421) writes and checks the SHA-256 manifest, and lists complete backups only.
- [`packages/pipeline/src/pipeline/record_backup.py:L422-L494`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L422-L494) creates a backup, records failures and interruptions, skips a run when a recent backup exists, and applies retention.
- [`packages/pipeline/src/pipeline/record_backup.py:L495-L569`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L495-L569) restores to a new or empty folder and adds the `backup`, `list`, `status`, `verify` and `restore` commands.
- [`packages/pipeline/tests/test_record_backup.py:L1-L463`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/tests/test_record_backup.py#L1-L463) covers the cases below with synthetic organizations.
- [`docs/record-backups.md:L1-L64`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/record-backups.md#L1-L64) explains backups, scheduling and restore.
- [`docs/roadmap.md:L18`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/roadmap.md#L18) adds the issue and what remains.

## Why

Git ignores live records, so `git worktree remove` deletes them without a warning. The repository had no way to back them up.

## Subsystem Impact

Pipeline records. This adds a separate command. Existing record locations and writers do not change, and nothing is scheduled.

## Verification

On Windows with Python 3.13.11:

- `python -B -m pytest -q tests/test_record_backup.py`: 33 passed. Covers two separate organizations, backups during active writes (rollback and WAL journals), an interrupted and a killed backup, damaged files, restore after `git worktree remove`, refused overwrites, retention, link escapes and long paths.
- Full pipeline suite, run in six parallel parts: 2,322 passed, 21 skipped. This ran before the last fix, which retries a file replaced while it is opened. The backup tests ran again after it.

Not run: Linux (CI covers it), a real organization's records, or a scheduled task.
