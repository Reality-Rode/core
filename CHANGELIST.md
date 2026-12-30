## Summary

Back up one organization's live records and definitions to a folder outside every checkout, and restore them to a new folder. Refs [#128](https://github.com/Reality-Rode/core/issues/128). Keeping live records outside the checkout follows in a second pull request.

## Changes

- [`packages/pipeline/src/pipeline/record_backup.py:L225-L491`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L225-L491) copies files without following links, uses SQLite's backup API, and reads each kind of record under the harness lock that its writers use.
- [`packages/pipeline/src/pipeline/record_backup.py:L492-L643`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L492-L643) writes and checks the SHA-256 manifest, and lists complete backups only.
- [`packages/pipeline/src/pipeline/record_backup.py:L644-L764`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L644-L764) creates a backup, records failures and interruptions, skips a run when a recent backup exists, and applies retention.
- [`packages/pipeline/src/pipeline/record_backup.py:L765-L850`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L765-L850) restores to a new or empty folder and adds the `backup`, `list`, `status`, `verify` and `restore` commands.
- [`packages/pipeline/tests/test_record_backup.py:L1-L1024`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/tests/test_record_backup.py#L1-L1024) covers the cases below with synthetic organizations.
- [`docs/record-backups.md:L1-L73`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/record-backups.md#L1-L73) explains backups, scheduling and restore.
- [`docs/roadmap.md:L18`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/roadmap.md#L18) adds the issue and what remains.

## Why

Git ignores live records, so `git worktree remove` deletes them without a warning. The repository had no way to back them up.

## Subsystem Impact

Pipeline records. This adds a separate command. Existing record locations and writers do not change, and nothing is scheduled.

## Verification

On Windows with Python 3.13.11:

- `python -B -m pytest -q tests/test_record_backup.py`: 72 passed, 2 skipped (Linux-only cases). Covers separate organizations, backups during active writes, live edits that must not fail, interrupted and killed backups, a full disk, damaged files, restore after `git worktree remove`, refused overwrites, retention, link escapes, long paths, and new folders under `data/`.
- Eleven safeguards were each removed in turn. The tests failed every time.
- Full pipeline suite, run in six parallel parts: 2,435 passed, 28 skipped. Later changes ran against the backup tests only: two cases for owner choices and unknown folders, private folder permissions on Linux, reporting an interrupted backup that started in the same second as the last one, and the fixes from a final review. Later merges from `main` are checked by CI.

An independent code review and a security review found problems, and this version fixes them. The largest were a command that could back up the wrong checkout, retention that could replace good backups with empty ones, and live writes that could fail on Windows during a backup. A final review found that Git's placeholder files hid a recreated checkout from the empty-records check, which is also fixed.

Not run: Linux (CI covers it), a real organization's records, or a scheduled task.
