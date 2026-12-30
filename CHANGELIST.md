## Summary

Select the warning and stop counts in Watchdog to hide or show either severity. Dismiss individual alerts that are no longer useful and restore them from **Dismissed alerts**.

Closes #72
Closes #73

## Changes

- [`dashboard/src/components/WatchdogPanel.tsx:L176-L487`](https://github.com/Reality-Rode/core/blob/feat/watchdog-alert-triage/dashboard/src/components/WatchdogPanel.tsx#L176-L487) adds keyboard-accessible filters, **Show all**, dismissal and restoration. The shield counts undismissed alerts even when a filter hides them.
- [`dashboard/src/lib/watchdog.ts:L82-L123`](https://github.com/Reality-Rode/core/blob/feat/watchdog-alert-triage/dashboard/src/lib/watchdog.ts#L82-L123) matches dismissals to a specific check and separates dismissed rows before applying severity filters.
- [`dashboard/scripts/watchdog.test.mjs:L32-L76`](https://github.com/Reality-Rode/core/blob/feat/watchdog-alert-triage/dashboard/scripts/watchdog.test.mjs#L32-L76) covers filter combinations, stable counts, reset acknowledgements, malformed storage, restoration and new checks.
- [`CHANGELIST.md:L1-L26`](https://github.com/Reality-Rode/core/blob/feat/watchdog-alert-triage/CHANGELIST.md#L1-L26) records the scope and verification for this pull request.

## Why

A long list of older stops can bury recent warnings. Users can decide which alerts are stale without choosing a time cutoff. A new alert timestamp or change in severity makes the alert eligible to appear again.

## Subsystem Impact

Only the Studio dashboard changes. Dismissals are stored in this browser per organization. If storage is blocked, the panel explains that changes last only for the page. Dismissing a stop leaves recovery requirements, recorded decisions and history intact.

## Verification

- From `dashboard` with Node 24, `node --experimental-strip-types --test scripts/watchdog.test.mjs` passed all 11 tests.
- `npm test` passed all 184 dashboard tests. `npm run build` passed with an existing Vite configuration compatibility warning.
- `git diff --check` passed. An isolated Chromium check with simulated alerts verified two-tab synchronization, high-contrast selection, keyboard filtering, Show all, dismiss, reload, restore, organization isolation, a newer check and blocked storage. No mutation requests were sent.
