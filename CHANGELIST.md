## Summary

Move Studio’s Watchdog into a floating shield. Hover to preview alerts or click, tap, or use the keyboard to keep the panel open.

## Changes

- [`dashboard/src/components/WatchdogPanel.tsx:L170-L416`](https://github.com/Reality-Rode/core/blob/feat/watchdog-shield/dashboard/src/components/WatchdogPanel.tsx#L170-L416) adds the shield, active count, dismissal controls and collapsible previous warnings.
- [`dashboard/src/lib/watchdog.ts:L57-L79`](https://github.com/Reality-Rode/core/blob/feat/watchdog-shield/dashboard/src/lib/watchdog.ts#L57-L79) compares token-only warnings with the current limits for the same workflow and role.
- [`dashboard/scripts/watchdog.test.mjs:L57-L90`](https://github.com/Reality-Rode/core/blob/feat/watchdog-shield/dashboard/scripts/watchdog.test.mjs#L57-L90) covers raised thresholds, equality, missing data, mixed causes, stops and history.
- [`docs/studio-watchdog.md:L3-L27`](https://github.com/Reality-Rode/core/blob/feat/watchdog-shield/docs/studio-watchdog.md#L3-L27) explains how to open the panel and find earlier warnings.
- [`CHANGELIST.md:L1-L25`](https://github.com/Reality-Rode/core/blob/feat/watchdog-shield/CHANGELIST.md#L1-L25) records the scope and verification for this pull request.

## Why

The inline panel took up space even when no action was needed. The shield keeps alerts visible and removes warnings from the count when a higher threshold puts the recorded context below the limit.

## Subsystem Impact

Studio changes how it displays saved decisions. Required stops and mixed-cause warnings remain visible. Enforcement, recovery, authorization and saved session data are unchanged.

## Verification

From `dashboard` with Node 24 and the matching installed Windows Rolldown binding available through `NODE_PATH`:

- `node --experimental-strip-types --test scripts/*.test.mjs` passed all 182 tests.
- `node node_modules/typescript/bin/tsc --noEmit` passed.
- `node node_modules/vite/bin/vite.js build` passed with an existing Vite configuration warning.
- Chromium checks with synthetic sessions covered hover, pinning, Escape, focus return, outside dismissal, a limit change and a 320 px viewport.
