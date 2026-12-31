## Summary

**Projects** now has a **Needs you** list: everything the harness knows is waiting for the owner, longest wait first.

This builds on the Projects page merged in #134.

## Changes

- [`packages/pipeline/src/pipeline/needs_you.py:L1-L142`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/packages/pipeline/src/pipeline/needs_you.py#L1-L142) reads Watchdog stops, managed runs and staged proposals, each on its own so one unreadable source does not hide the others.
- [`packages/pipeline/src/pipeline/project_board.py:L789-L861`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/packages/pipeline/src/pipeline/project_board.py#L789-L861) builds the list, longest wait first, and links each item to its feature after moves and merges.
- [`packages/pipeline/src/pipeline/run_management.py:L338-L343`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/packages/pipeline/src/pipeline/run_management.py#L338-L343) lists active runs and their health without an operator credential or any change to a run. One listing now shares one controller.
- [`packages/pipeline/tests/test_needs_you.py:L1-L355`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/packages/pipeline/tests/test_needs_you.py#L1-L355) covers each source appearing and clearing, other organizations, damaged records, privacy and that reading changes nothing.
- [`dashboard/server/projectBoardPlugin.ts:L93-L110`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/server/projectBoardPlugin.ts#L93-L110) adds the read-only `/projects/needs` route with the same checks as the board.
- [`dashboard/src/lib/needsYou.ts:L1-L183`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/lib/needsYou.ts#L1-L183) holds the list rules, wording, links and polling.
- [`dashboard/src/components/projects/NeedsList.tsx:L1-L70`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/components/projects/NeedsList.tsx#L1-L70) shows the tabs and the list.
- [`dashboard/src/lib/projectBoard.ts:L58-L332`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/lib/projectBoard.ts#L58-L332) adds the Needs you status. The board and the list now share one poller.
- [`dashboard/src/pages/Projects.tsx:L71-L78`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/pages/Projects.tsx#L71-L78) adds the `?view=needs` view.
- [`dashboard/src/components/shell.tsx:L44-L68`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/components/shell.tsx#L44-L68) shows the count beside Projects in the menu.
- [`dashboard/src/pages/Studio.tsx:L390-L395`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/pages/Studio.tsx#L390-L395) opens the Watchdog shield from a `?watchdog=open` link, once.
- [`dashboard/src/components/WatchdogPanel.tsx:L263-L263`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/src/components/WatchdogPanel.tsx#L263-L263) tells the count straight away when a stop is dismissed.
- [`dashboard/scripts/needs-you.test.mjs:L1-L215`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/dashboard/scripts/needs-you.test.mjs#L1-L215) tests the page logic.
- [`docs/ui-spec.md:L44-L56`](https://github.com/Reality-Rode/core/blob/feat/needs-you-vd3/docs/ui-spec.md#L44-L56) describes the list.

## Why

Stopped sessions, paused runs and proposals to review were each shown in a different place, so it was easy to miss that work was waiting.

What is listed:

- **Watchdog stops** in the organization's own data folder, with the shield's own rules and dismissals. Warnings are not listed.
- **Managed runs** that are paused, or that cannot go on because an assignment expired, a delivery is uncertain or the workflow changed. A run whose worker still has time is not listed.
- **Staged proposals.**

Each item says why it waits, for how long and where to act. It goes away when its cause is resolved. A feature with a waiting item shows **Needs you**, and the menu shows the count.

## Subsystem Impact

One read-only endpoint, one page view and one small Python module. No hooks, recorders, exports or dependencies change, and nothing is written except the board's own cache, which is rebuilt once.

Limits:

- While records are first read, the list shows progress instead of items. Proposals and runs have no such time limit: 1,000 new synthetic proposals took about 11 s.
- An ordinary chat waiting for an answer cannot be detected yet. The page says so. Quiet chats are not listed.
- Stops from linked worktrees are not listed, matching the shield.
- Some older stops have no recorded time. They show "Wait time not recorded" and come last.
- Dismissals are kept in the browser, as in the shield, so another browser can show a different count.
- If a workflow changes while a worker still holds its assignment, the run is listed when the assignment expires or the controller next checks it.

## Verification

- `npm test` in `dashboard`: 282 passed, 0 failed, including a new check that Claude Code token use counts on a feature and still shows "Not recorded" when missing. `npm run build`: passed.
- Python tests for this list, the project board, run management, the Watchdog, organization isolation, the live catalog and Claude Code token use: 239 passed.
- Browser check with a synthetic organization holding two stops, a real paused run and a proposal, in light and dark themes and at 375 px with no sideways scrolling. All four were listed with the right links. Dismissing a stop, cancelling the run and discarding the proposal each removed its item. Session, run history and proposal files were unchanged by browsing.
- With opening each file slowed to 1.2 s, the list showed how many records had been read, never an empty list, and then filled in without an error.
- Independent code and security reviews ran. Their one medium finding and most low ones are fixed. One low one remains: a stop whose session ID looks like a path or secret stays listed after it is dismissed in the shield, until it is acknowledged or closed.
- Not run: Firefox, Safari, macOS and Linux by hand, and a screen reader.
