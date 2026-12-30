## Summary

A failing page or panel no longer blanks the dashboard.

## Changes

- [`dashboard/src/components/ErrorBoundary.tsx:L1-L51`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/components/ErrorBoundary.tsx#L1-L51) adds the boundary, with page and panel forms, Try again or Reload page, closed technical details and a reset key.
- [`dashboard/src/lib/errorBoundary.ts:L1-L12`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/lib/errorBoundary.ts#L1-L12) recognizes a failed module load in Chromium, Firefox, Safari and Vite wording.
- [`dashboard/src/components/shell.tsx:L259-L271`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/components/shell.tsx#L259-L271) keeps the header, selectors and navigation usable when a page fails. Navigating clears the error.
- [`dashboard/src/main.tsx:L12-L15`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/main.tsx#L12-L15) adds a last-resort boundary around the whole app.
- [`dashboard/src/components/EfficiencySummary.tsx:L7-L11`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/components/EfficiencySummary.tsx#L7-L11) summarizes runs inside the panel, so on Overview a bad record fails only that panel.
- [`dashboard/src/pages/Overview.tsx:L107-L166`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Overview.tsx#L107-L166) isolates the job results, cost, review returns and check history panels. A refresh that returns data clears a failed one.
- [`dashboard/src/pages/Economics.tsx:L160-L161`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Economics.tsx#L160-L161) isolates the cost summary and token ledger.
- [`dashboard/src/pages/Evals.tsx:L220-L228`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Evals.tsx#L220-L228) isolates the scenario results.
- [`dashboard/src/pages/Workflow.tsx:L358-L384`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Workflow.tsx#L358-L384) isolates the team map, run controls and session controls.
- [`dashboard/src/pages/Settings.tsx:L78-L81`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Settings.tsx#L78-L81) isolates team directories and AI connections.
- [`dashboard/src/pages/Studio.tsx:L1182-L1182`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/src/pages/Studio.tsx#L1182-L1182) isolates the run watchdog.
- [`dashboard/scripts/error-boundary.test.mjs:L1-L171`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/scripts/error-boundary.test.mjs#L1-L171) mounts the boundary with React on a minimal stand-in DOM.
- [`dashboard/package.json:L8-L8`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/dashboard/package.json#L8-L8) adds that test to `npm test`.
- [`docs/ui-spec.md:L167-L170`](https://github.com/Reality-Rode/core/blob/feat/dashboard-error-boundary-vd1/docs/ui-spec.md#L167-L170) describes what users see.

## Why

The dashboard had no error boundary, so one unexpected record shape removed every page, including the navigation needed to leave it.

## Subsystem Impact

Dashboard interface only. No data, server, pipeline or dependency changes. Healthy pages and panels render as before.

## Verification

Run in `dashboard` after rebasing on the current `main`:

- `npm test`: 226 passed, 0 failed. This includes the four new tests in `scripts/error-boundary.test.mjs`.
- `npm run build`: passed.
- Browser check with synthetic records at desktop width and at 375 px. Replies were replaced from the console to cause each failure.
  - A malformed metrics reply failed only the review returns panel. **Try again** recovered it, and so did **Refresh overview** with good data.
  - A malformed results reply failed the Overview page. The menu still opened, and choosing another page cleared the error.
  - With the server stopped, opening a page for the first time offered **Reload page**.
- Not run: Firefox and Safari. Only their error messages are covered, by the unit test. The boundaries on other pages were built and type-checked but not made to fail in a browser.
