## Summary

A new **Projects** page shows each project's features, their status and the work not yet sorted, using records the harness already has.

## Changes

- [`packages/pipeline/src/pipeline/project_board.py:L1-L1066`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/packages/pipeline/src/pipeline/project_board.py#L1-L1066) builds the board from existing session records, run history and managed runs, and saves the owner's choices beside them.
- [`packages/pipeline/tests/test_project_board.py:L1-L942`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/packages/pipeline/tests/test_project_board.py#L1-L942) covers grouping, statuses, choices, damaged files, privacy and organization separation.
- [`dashboard/server/projectBoardPlugin.ts:L1-L127`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/server/projectBoardPlugin.ts#L1-L127) serves the small index and one feature's work from one long-lived reader, with unchanged replies answered as 304.
- [`dashboard/server/authoringPlugin.ts:L467-L499`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/server/authoringPlugin.ts#L467-L499) accepts a save behind the existing token, origin and host checks and passes it to that reader. The same file no longer crashes on a request for `//`.
- [`dashboard/server/liveDataPlugin.ts:L358-L360`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/server/liveDataPlugin.ts#L358-L360) keeps the board's own files from triggering a dashboard refresh.
- [`dashboard/vite.config.ts:L9-L10`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/vite.config.ts#L9-L10) loads the plugin.
- [`dashboard/src/pages/Projects.tsx:L1-L101`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/pages/Projects.tsx#L1-L101) adds the Projects page.
- [`dashboard/src/lib/projectBoard.ts:L1-L394`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/lib/projectBoard.ts#L1-L394) holds status rules, sorting, polling, token totals and saving, without React components.
- [`dashboard/src/components/projects/Board.tsx:L1-L113`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/Board.tsx#L1-L113) lists projects and features.
- [`dashboard/src/components/projects/FeatureView.tsx:L1-L117`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/FeatureView.tsx#L1-L117) shows one feature, with rename, merge and done.
- [`dashboard/src/components/projects/UnsortedView.tsx:L1-L23`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/UnsortedView.tsx#L1-L23) lists work with no feature.
- [`dashboard/src/components/projects/WorkList.tsx:L1-L103`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/WorkList.tsx#L1-L103) lists sessions and runs and lets the owner select them.
- [`dashboard/src/components/projects/MoveDialog.tsx:L1-L99`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/MoveDialog.tsx#L1-L99) moves selected work to an existing feature, a new one or back to Unsorted.
- [`dashboard/src/components/projects/TokenUse.tsx:L1-L38`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/projects/TokenUse.tsx#L1-L38) shows token use, or "Not recorded".
- [`dashboard/src/components/shell.tsx:L22-L22`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/components/shell.tsx#L22-L22) adds the menu entry.
- [`dashboard/src/lib/studioRequest.ts:L49-L49`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/src/lib/studioRequest.ts#L49-L49) lets a small save finish after the user leaves the page.
- [`dashboard/scripts/project-board.test.mjs:L1-L298`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/scripts/project-board.test.mjs#L1-L298) tests the page logic.
- [`dashboard/scripts/project-board-server.test.mjs:L1-L238`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/dashboard/scripts/project-board-server.test.mjs#L1-L238) tests the server routes, including a client that disconnects during a save.
- [`docs/ui-spec.md:L26-L42`](https://github.com/Reality-Rode/core/blob/feat/projects-board-vd2/docs/ui-spec.md#L26-L42) describes the page.

## Why

Sessions could only be read one at a time. There was no view of which feature they belonged to, how it was going or what had been left loose.

How it works:

- Projects are Git repositories. Linked worktrees collapse into one project.
- Work joins a feature by its shared workflow run. The owner's own move always wins. Everything else is listed as Unsorted.
- A feature is Active for 15 minutes after its last record, then Quiet. A failed last result or a review that sent work back shows Needs attention. Done is set only by the owner. A session's own "completed" flag is not used.
- Renames, merges, moves and done marks are saved in `project-board/board.json` in the organization's data folder. Session and run records are never changed.

## Subsystem Impact

Adds one page, one read-only endpoint, one Studio save command and one Python module. It adds a `project-board` folder to an organization's data, which backups should include. No hooks, recorders, exports or dependencies change.

Limits:

- Removed worktrees rejoin their project only for the organization's own repository. For other repositories they appear under the old folder's name. Git is never run in a repository that is only named by a record.
- Names that look like a password, key or path are refused, including some harmless ones such as "Password: reset page".
- Records marked as experiments are left out. A comparison run recorded without that mark cannot be recognized.
- The Team selector does not filter this page.
- The first read of a large history can be slow, mostly waiting for virus scanning. It reads eight files at a time and works in steps of about five seconds, so it can't run into the server's two-minute limit. The page shows how many records have been read. Later reads use a cache.
- Records that are locked during the first read are added over the next checks. The page does not say that they are missing until then.
- A save made before the first read has finished is refused with a request to try again.

## Verification

- `npm test` in `dashboard`: 266 passed, 0 failed. `npm run build`: passed.
- Python tests for the board, organization separation, live catalog and dashboard sources: 90 passed.
- First read of 1,070 freshly written synthetic files: 79 to 103 s before reading in parallel, 14 to 20 s after.
- With opening each file slowed to 1.2 s, the first read took longer than two minutes. In a browser the page showed progress throughout and then the board, with no error.
- Browser check with a synthetic organization: grouping with linked and removed worktrees, rename, refused name, undo merge, mark done, create a feature by keyboard, move to a feature, move back to Unsorted, dark and light themes, and 375 px width with no sideways scrolling. Undo merge and create were each saved even though the page was left at once. A rename took about 0.15 s. No synthetic session or run record changed.
- Independent code and security reviews ran, and their medium findings are fixed. Two low findings remain. The first is the locked records described above. The second is that a local link that points to a network share is still followed while looking for a repository. Using that needs the ability to create links on the computer.
- Not run: Firefox, Safari, macOS and Linux by hand, and two windows editing the board at the same moment in a browser (unit tests cover it).
