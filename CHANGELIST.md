## Summary

A phone that is signed in to the phone page (#204) can now browse the dashboard for every organization, read-only. The view without a sign-in is unchanged and stays limited to Default.

## Changes

- [`dashboard/server/phoneAccess.ts:L355`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/dashboard/server/phoneAccess.ts#L355) serves the built dashboard to a signed-in phone. Files are looked up by exact name in the build, so a request can't name another file.
- [`dashboard/server/phoneAccess.ts:L373`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/dashboard/server/phoneAccess.ts#L373) passes on one organization's exported data files, after checking the name and the organization.
- [`dashboard/server/authoringPlugin.ts:L417`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/dashboard/server/authoringPlugin.ts#L417) builds the pages into a temporary folder when phone access starts. The folder is removed when it stops.
- [`dashboard/server/phone/phone.js:L99`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/dashboard/server/phone/phone.js#L99) lists the organizations on the phone's first page.
- [`dashboard/src/components/shell.tsx:L57`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/dashboard/src/components/shell.tsx#L57) adds **Approve proposals** to the menu on the phone. Studio points there too.
- [`docs/phone-approvals.md:L1`](https://github.com/Reality-Rode/core/blob/feat/phone-organizations/docs/phone-approvals.md#L1) explains what the phone can see and what a lost phone would expose.

## Why

On the phone, Benjamin saw only Default in the organization menu. Showing the others needs a sign-in, because they contain private activity, documents and costs.

## Subsystem Impact

Dashboard only. The phone still can't change anything except by approving or rejecting a proposal. The Projects page keeps answering only on the computer.

## Verification

On Linux with Node 22, level with `main` at 0f7c2c6:

- `npm test` in `dashboard`: 374 passed. `npm run build`: passed.
- In Chrome at iPhone size on this version: signed in, opened four pages of Default and returned to the proposals. On an earlier version, against the real dashboard with two organizations: signed in, opened RTS Studio, visited ten pages, switched to Default and returned to the proposals. The only failed requests were the sign-in check and the Projects page's.
- The tests cover access without a sign-in, after a disconnect, from other sites and with paths that point outside the build.
- An independent security review found nothing blocking. Its two low findings are fixed and tested: data already on its way when a phone is disconnected, and a page that stayed open when its temporary folder could not be made. A second review found nothing blocking either. Its two main findings, about settings that could not be saved and a second dashboard, were fixed in #204.

Not tested: a real phone, Safari and Windows.
