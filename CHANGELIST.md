# Changelist

## Summary

Add a hosting policy and a read-only companion for viewing the default organization's live dashboard from a phone on a trusted LAN. Keep the desktop and its authoring service on loopback.

## Changes

- [`knowledge/policy-dashboard-lan.md:L1-L15`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/knowledge/policy-dashboard-lan.md#L1-L15) — Define when to share, when to stay local and how to verify the two listeners.
- [`dashboard/README.md:L17-L24`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/README.md#L17-L24) — Document setup, subnet exposure, access checks and shutdown.
- [`dashboard/package.json:L5-L9`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/package.json#L5-L9) — Replace the wildcard Vite LAN command with the dedicated viewer.
- [`dashboard/scripts/lan.mjs:L1-L114`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/scripts/lan.mjs#L1-L114) — Serve an in-memory UI and a fixed set of live reports on one explicit private address. Restrict clients to the local subnet and exclude write endpoints and development assets.
- [`dashboard/scripts/lan.test.mjs:L1-L106`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/scripts/lan.test.mjs#L1-L106) — Check address selection, client scope, report forwarding, routing and refusal behavior.
- [`dashboard/src/components/shell.tsx:L33-L36`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/components/shell.tsx#L33-L36), [`dashboard/src/components/shell.tsx:L87-L93`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/components/shell.tsx#L87-L93) — Add a page selector on narrow screens where the sidebar is hidden.
- [`dashboard/src/pages/Knowledge.tsx:L15-L17`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Knowledge.tsx#L15-L17), [`dashboard/src/pages/Knowledge.tsx:L134-L139`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Knowledge.tsx#L134-L139), [`dashboard/src/pages/Knowledge.tsx:L260-L301`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Knowledge.tsx#L260-L301) — Hide note creation and acceptance without the desktop notes capability.
- [`dashboard/src/pages/Studio.tsx:L660-L691`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Studio.tsx#L660-L691), [`dashboard/src/pages/Studio.tsx:L772-L777`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Studio.tsx#L772-L777), [`dashboard/src/pages/Studio.tsx:L848-L928`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Studio.tsx#L848-L928), [`dashboard/src/pages/Studio.tsx:L1095-L1099`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/dashboard/src/pages/Studio.tsx#L1095-L1099) — Keep browsing available and hide actions that require the local authoring service.
- [`.github/workflows/ci.yml:L162-L166`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/.github/workflows/ci.yml#L162-L166) — Run the viewer checks with the dashboard build.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/dashboard-lan-policy/CHANGELIST.md#L1) — Record this pull request's scope and verification.

## Why

The owner wants live economics, traces and evaluations on a phone while desktop editing stays available. Publishing the development server on every interface would expose more than the phone needs.

## Subsystem Impact

The viewer uses unencrypted HTTP. All devices on the selected trusted subnet can read default-organization reports, including notes, proposals and traces. Other organizations, write APIs, Vite internals and editor credentials are excluded. No new dependencies, firewall rules, router changes or public tunnels.

## Verification

- In dashboard, `node --experimental-strip-types --test scripts/shadowing.test.mjs scripts/lan.test.mjs` passed all 10 tests on Node 22. `npm run build` passed with the existing bundle-size advisory.
- `node scripts/lan.mjs <trusted-IPv4>` served live data on port 5174 alongside the desktop on 5173. HTTP probes confirmed 403 on mismatched hosts and origins, 404 on development, authoring and other-organization routes, and 405 on writes.
- Chromium at 390×844 on the host loaded Economics, Evals and Traces over the LAN address. Studio and Company notes hid editing controls. Dotted trace links loaded. A separate physical phone was unavailable for testing.
- The knowledge store loaded the new policy and marked it current.
