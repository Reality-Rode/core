## Summary

Use **Dismiss all** to clear current Watchdog warnings and stops in the selected team or organization. The button shows how many alerts it affects. A note appears when the count includes alerts hidden by severity filters.

Closes #75

## Changes

- [`dashboard/src/components/WatchdogPanel.tsx:L190-L514`](https://github.com/Reality-Rode/core/blob/feat/watchdog-dismiss-all/dashboard/src/components/WatchdogPanel.tsx#L190-L514) adds the count, filter notice and **Undo dismiss all**. Individual restores remove only the restored alert from the batch.
- [`dashboard/src/lib/watchdog.ts:L98-L115`](https://github.com/Reality-Rode/core/blob/feat/watchdog-dismiss-all/dashboard/src/lib/watchdog.ts#L98-L115) records which checks the batch dismissed so Undo preserves earlier and unrelated dismissals.
- [`dashboard/scripts/watchdog.test.mjs:L71-L105`](https://github.com/Reality-Rode/core/blob/feat/watchdog-dismiss-all/dashboard/scripts/watchdog.test.mjs#L71-L105) tests filtered alerts, team scope, history, acknowledgements, new checks and undo.
- [`CHANGELIST.md:L1-L26`](https://github.com/Reality-Rode/core/blob/feat/watchdog-dismiss-all/CHANGELIST.md#L1-L26) documents this change and its verification.

## Why

People with a long backlog can clear it in one action and undo the last batch if they change their mind.

## Subsystem Impact

Dismissals use the existing organization-specific browser storage. Undo is available in the current panel session and scope. After reload, individual alerts can still be restored from **Dismissed alerts**. Stop enforcement and session history stay intact.

## Verification

- In `dashboard` with Node 24, `node --experimental-strip-types --test scripts/watchdog.test.mjs` passed all 13 tests.
- `npm test` passed all 186 dashboard tests. `npm run build` succeeded with the existing Vite configuration warning.
- `git diff --check` passed. Chromium with simulated alerts verified keyboard activation, filtered counts, team and organization isolation, reload, blocked storage, fresh checks and undo after individual changes. No server mutations occurred.
