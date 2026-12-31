## Summary

Find an artist's drafts when they are saved in a Git worktree, and refuse a review that matches no files.

## Changes

- [`packages/pipeline/src/pipeline/review_links.py`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/packages/pipeline/src/pipeline/review_links.py) looks in the repository's other worktrees when the project folder has none of the author's assigned folders. It uses the only worktree that has them, and asks the reviewer to confirm the author. If several have them, or the folders are split between checkouts, it refuses and asks for `--submission`.
- It refuses a review with no files and any `--submission` path without files. Only a deletion that the author's last Git check recorded counts as an empty submission, and the reviewer is told.
- For Studio authors, it ignores changes outside their assigned paths. Another person's edit in the shared folder no longer stands in for the draft.
- Outside Studio, it reads the checkout that the author's session recorded, and refuses if that can't be found.
- [`packages/pipeline/tests/test_review_links.py`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/packages/pipeline/tests/test_review_links.py) covers these cases with real Git worktrees. [`docs/review-ledger.md`](https://github.com/Reality-Rode/core/blob/fix/review-worktree-files/docs/review-ledger.md#review-a-specialist-ticket) explains the rules.

## Why

Linked reviews only looked in the team's project folder. The first real reviews were of uncommitted drafts in a worktree, so the review opened with 0 files and nothing stopped it. A verdict there would not have been tied to any version of the work.

**Please check this choice.** If the project folder has the author's folders, that copy is used even if a worktree has a newer one. The harness can't tell which is meant, so the reviewer's instructions name the folder it used and list the other worktrees. `--submission` selects another copy.

## Subsystem Impact

Only `admit --reviews`. Some reviews that used to open are now refused, each with a reason and a next step. Work held only in memory by a read-only ticket can still be reviewed. Reviews that are already open don't change.

## Verification

- Full pipeline test suite on Linux with Python 3.13: 3,338 passed, 12 skipped, 0 failed.
- An independent review in three rounds found six blocking problems and several smaller ones. All six are fixed. The reviewer described the last fix and said it would approve with that change. It has not rechecked that final edit.
- Reviewing 1,000 deleted files took 0.3 seconds in the reviewer's test.
- Not run against live records. GitHub's checks run only part of this on Windows.
