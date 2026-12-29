## Summary

The local dashboard checks for updates when a page loads. **Update Dashboard** appears when the official `origin/main` has newer dashboard files and the local `main` branch can fast-forward. The confirmation explains that updating affects the entire RealityRode checkout and reloads the page.

## Changes

- [`dashboard/src/components/shell.tsx:L64-L102`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/src/components/shell.tsx#L64-L102) Check on page navigation, confirm the update, and reload after success.
- [`dashboard/src/lib/api.ts:L650-L657`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/src/lib/api.ts#L650-L657) Use the existing authenticated client for version checks and update requests.
- [`dashboard/server/authoringPlugin.ts:L456-L463`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/server/authoringPlugin.ts#L456-L463) Handle checks and updates behind the local authoring access controls.
- [`dashboard/server/dashboardUpdate.ts:L1-L61`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/server/dashboardUpdate.ts#L1-L61) Check the official remote for dashboard changes and allow only a fast-forward of a clean `main` checkout.
- [`dashboard/scripts/dashboard-update.test.mjs:L1-L67`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/scripts/dashboard-update.test.mjs#L1-L67) Exercise updates, unrelated changes, local edits, divergent branches, and unavailable remotes in temporary repositories.
- [`dashboard/scripts/onboarding-server.test.mjs:L37-L49`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/scripts/onboarding-server.test.mjs#L37-L49) Verify that unauthenticated, cross-origin, and nonlocal requests are refused.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/package.json#L8) Run the update tests with the dashboard suite.
- [`dashboard/README.md:L17-L21`](https://github.com/Reality-Rode/core/blob/b3277a8f76aa8c34cc73d24b8706065d6348536a/dashboard/README.md#L17-L21) Explain when the button appears and what to do if dependencies change.

## Why

Users can see when an update is available without checking Git themselves. The check runs in the background and stays quiet when the remote is unavailable.

## Subsystem Impact

The dashboard shell and local authoring server handle updates. Local edits block the update. Feature branches, static previews, and read-only viewers skip the check.

## Verification

From `dashboard` with Node 24, `npm test` passed all 166 tests and `npm run build` completed successfully. A Chromium check with mocked API responses verified that the button fits at 375 pixels, cancellation sends no update, and a successful retry reloads the page and hides the button.
