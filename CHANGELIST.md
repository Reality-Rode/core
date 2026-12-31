## Summary

Find an artist's drafts when they are saved in a Git worktree, and refuse a review that matches no files.

## Changes

- [`packages/pipeline/src/pipeline/review_links.py`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/packages/pipeline/src/pipeline/review_links.py) looks in the repository's other worktrees when the project folder has none of the author's files. If several worktrees hold them, it asks for `--submission`. It refuses an empty review, and any path named with `--submission` that holds no files, unless Git shows the file was deleted. The reviewer's instructions name the folder that was used.
- [`packages/pipeline/tests/test_review_links.py`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/packages/pipeline/tests/test_review_links.py) covers a draft in a worktree from return to an accepted second round, an empty review, a mistyped path and two worktrees with the same files.
- [`docs/review-ledger.md`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/docs/review-ledger.md#review-a-specialist-ticket) explains both rules.

## Why

Linked reviews only looked in the team's project folder. The first real reviews were of uncommitted drafts in a worktree, so the review opened with 0 files and nothing stopped it. A verdict there would not have been tied to any version of the work.

**Please check this choice.** The project folder is used whenever it has any of the files, even if a worktree has a newer copy. The harness can't tell which copy is meant, so the instructions name the folder and `--submission` selects another.

## Subsystem Impact

Only `admit --reviews`. A review with no files used to open with a count of 0. It is now refused if the author has assigned paths, and the reviewer can run the same admission again. Work held only in memory, with no assigned paths, can still be reviewed. Reviews that are already open don't change.

## Verification

- Full pipeline test suite on Linux with Python 3.13: 2,987 passed, 12 skipped, 0 failed.
- The new test creates real Git worktrees and runs the command line from the artist's ticket to an accepted second round.
- The empty review was reproduced on `main` with synthetic records before the fix.
- Not run on Windows or against live records.
