## Summary

Make the dashboard default to a high contrast dark theme, with a persistent light theme option.

## Changes

- [`dashboard/index.html:L2-L13`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/index.html#L2-L13) Set the dark startup default and page color scheme to avoid a bright flash before the app loads.
- [`dashboard/assets/theme.js:L1-L8`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/assets/theme.js#L1-L8) Apply a saved light preference before styles render, while safely defaulting to dark when storage is blocked.
- [`dashboard/src/lib/theme.ts:L1-L20`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/lib/theme.ts#L1-L20) Read and save the theme preference with storage failure handling.
- [`dashboard/src/main.tsx:L1-L11`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/main.tsx#L1-L11) Initialize the app theme from the saved preference.
- [`dashboard/src/components/shell.tsx:L101-L124`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/components/shell.tsx#L101-L124) Add a labeled theme toggle and adapt the brand mark for dark mode.
- [`dashboard/src/styles.css:L83-L260`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/styles.css#L83-L260) Add dark color tokens and accessible styling for navigation, focus, status, charts, and forced colors.
- [`dashboard/src/components/shadowInterview.css:L38-L68`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/components/shadowInterview.css#L38-L68) Apply theme-aware colors to the interview dialog, controls, callouts, and backdrop.
- [`dashboard/src/pages/Overview.tsx:L106-L115`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/pages/Overview.tsx#L106-L115) Mark run summary and progress elements for legible dark theme status styling.
- [`dashboard/src/components/JobSummary.tsx:L4-L29`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/components/JobSummary.tsx#L4-L29) Add stable outcome identifiers and styling hooks for job summary status values.
- [`dashboard/src/components/InjectionBenchmark.tsx:L45-L50`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/components/InjectionBenchmark.tsx#L45-L50) and [`dashboard/src/pages/Correlation.tsx:L123-L132`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/pages/Correlation.tsx#L123-L132) Theme chart tooltips for both palettes.
- [`dashboard/src/components/icons.tsx:L55-L72`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/src/components/icons.tsx#L55-L72) Export sun and moon icons for the toggle.
- [`dashboard/vite.config.ts:L10-L35`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/vite.config.ts#L10-L35) Inject and emit the early theme script in built dashboard HTML.
- [`dashboard/scripts/theme.test.mjs:L1-L80`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/scripts/theme.test.mjs#L1-L80) Cover startup, persistence, unavailable storage, and build script ordering.
- [`dashboard/package.json:L5-L9`](https://github.com/Reality-Rode/core/blob/design/dark-previews-p7d4/dashboard/package.json#L5-L9) Include theme coverage in the dashboard test command.

## Why

A high contrast dark default improves readability in dim environments, while the light option lets users choose a familiar palette and keeps that choice across page loads.

## Subsystem Impact

The dashboard shell and theme tokens now support dark and light appearances. Startup, persistence, chart surfaces, branding, and forced color accessibility follow the selected theme. No pipeline behavior changes.

## Verification

- In `dashboard`, `npm ci --no-fund --no-audit --prefer-offline` passed.
- In `dashboard`, `npm test` passed 208 tests.
- In `dashboard`, `npm run build` passed.
- `git diff --check` passed.
- Playwright with synthetic data verified the dark default, saved light theme before mount under strict CSP, blocked storage, keyboard interaction, 320–1400px layouts, dialogs, and charts.
