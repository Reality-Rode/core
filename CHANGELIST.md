## Summary

Back up one organization's live records and definitions to a folder outside every checkout, and restore them to a new folder. Refs [#128](https://github.com/Reality-Rode/core/issues/128). Keeping live records outside the checkout follows in a second pull request.

## Changes

- [`packages/pipeline/src/pipeline/record_backup.py:L200-L460`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L200-L460) copies files without following links, uses SQLite's backup API, and reads each kind of record under the harness lock that its writers use.
- [`packages/pipeline/src/pipeline/record_backup.py:L461-L610`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L461-L610) writes and checks the SHA-256 manifest, and lists complete backups only.
- [`packages/pipeline/src/pipeline/record_backup.py:L611-L726`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L611-L726) creates a backup, records failures and interruptions, skips a run when a recent backup exists, and applies retention.
- [`packages/pipeline/src/pipeline/record_backup.py:L727-L810`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/src/pipeline/record_backup.py#L727-L810) restores to a new or empty folder and adds the `backup`, `list`, `status`, `verify` and `restore` commands.
- [`packages/pipeline/tests/test_record_backup.py:L1-L899`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/packages/pipeline/tests/test_record_backup.py#L1-L899) covers the cases below with synthetic organizations.
- [`docs/record-backups.md:L1-L73`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/record-backups.md#L1-L73) explains backups, scheduling and restore.
- [`docs/roadmap.md:L18`](https://github.com/Reality-Rode/core/blob/feat/record-backup-128/docs/roadmap.md#L18) adds the issue and what remains.

## Why

Git ignores live records, so `git worktree remove` deletes them without a warning. The repository had no way to back them up.

## Subsystem Impact

Pipeline records. This adds a separate command. Existing record locations and writers do not change, and nothing is scheduled.

## Verification

On Windows with Python 3.13.11:

- `python -B -m pytest -q tests/test_record_backup.py`: 64 passed, 2 skipped (Linux-only cases). Covers separate organizations, backups during active writes, live edits that must not fail, interrupted and killed backups, a full disk, damaged files, restore after `git worktree remove`, refused overwrites, retention, link escapes, long paths, and new folders under `data/`.
- Eleven safeguards were each removed in turn. The tests failed every time.
- Full pipeline suite, run in six parallel parts: 2,435 passed, 28 skipped. The last two backup cases, for owner choices and unknown folders, were added after it and ran on their own. [#133](https://github.com/Reality-Rode/core/pull/133) was merged in later and is checked by CI.

An independent code review and a security review found problems, and this version fixes them. The largest were a command that could back up the wrong checkout, retention that could replace good backups with empty ones, and live writes that could fail on Windows during a backup.

Not run: Linux (CI covers it), a real organization's records, or a scheduled task.
