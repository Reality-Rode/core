## Summary

Use the supplied Reality Rode wordmark in the desktop sidebar and the standalone mark in the mobile header and browser tab.

## Changes

- [dashboard/src/components/shell.tsx:L37-L121](https://github.com/Reality-Rode/core/blob/feat/dashboard-branding/dashboard/src/components/shell.tsx#L37-L121) replaces the placeholder and lets search shrink on narrow screens.
- [dashboard/index.html:L5](https://github.com/Reality-Rode/core/blob/feat/dashboard-branding/dashboard/index.html#L5) points the favicon at the standalone PNG.
- [dashboard/public/reality-rode-logo.png:L1](https://github.com/Reality-Rode/core/blob/feat/dashboard-branding/dashboard/public/reality-rode-logo.png#L1) supplies the transparent wordmark.
- [dashboard/public/reality-rode-mark.png:L1](https://github.com/Reality-Rode/core/blob/feat/dashboard-branding/dashboard/public/reality-rode-mark.png#L1) supplies the compact mark.

## Why

The sidebar has room for the full name. The standalone mark stays recognizable in small spaces and leaves room for search.

## Subsystem Impact

Only dashboard branding and header layout change. Both assets load locally. No new dependencies or telemetry changes.

## Verification

- `npm run build` passed in `dashboard` on Node 22.20.0 after restoring the locked Rolldown Windows binding from the local checkout. Vite reported configuration and chunk size warnings.
- `(Get-Content scripts/smoke.mjs -Raw).Replace('4183','42873') | node --input-type=module` passed on an isolated port. The app and metrics endpoint both returned HTTP 200.
- Edge checks at 1440px and 320px confirmed the correct logo, all 11 desktop navigation links, no mobile overflow and a working PNG favicon.
