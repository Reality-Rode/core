## Summary

Benjamin can approve and reject Studio proposals from a phone on the home network, for every organization. It is off until they turn it on in **Data and settings**. The phone uses a small HTTPS page of its own and signs in with a one-time code. The dashboard itself stays on `127.0.0.1`.

This stays a draft until 0.2.0 (#190) is out.

## Changes

- [`docs/phone-approvals.md:L1`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/docs/phone-approvals.md#L1) is the guide: how to connect a phone, what it can do, how it is protected and the limits.
- [`dashboard/server/phoneAccess.ts:L304`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phoneAccess.ts#L304) answers the phone: three fixed files and six requests. It checks the caller's address, `Host`, `Origin` and sign-in, then asks the existing authoring routes.
- [`dashboard/server/phoneAccess.ts:L140`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phoneAccess.ts#L140) decides on the server what a phone may not approve, with the same rules as bulk approval.
- [`dashboard/server/phoneAccess.ts:L279`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phoneAccess.ts#L279) exchanges the code (8 digits, one use, five minutes, five tries) for a 30-day sign-in. Only a hash is stored.
- [`dashboard/server/phoneAccess.ts:L375`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phoneAccess.ts#L375) opens the page on one address of the computer. On another network it closes, and it comes back with the address. Only the owner can move it.
- [`dashboard/server/phoneCertificate.ts:L21`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phoneCertificate.ts#L21) makes the self-signed certificate without a new dependency.
- [`dashboard/server/phone/phone.js:L6`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/phone/phone.js#L6) is the page. It shows proposals as plain text only, with invisible characters as codes.
- [`dashboard/server/authoringPlugin.ts:L401`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/server/authoringPlugin.ts#L401) connects it to the dashboard. A dashboard that is open to the network never starts it.
- [`dashboard/src/components/PhoneAccess.tsx:L7`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/src/components/PhoneAccess.tsx#L7) is the settings section: turn on or off, connect and disconnect phones.
- [`dashboard/src/lib/proposalReview.ts:L12`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/src/lib/proposalReview.ts#L12) is moved from `bulkProposals.ts` so that the server can use it without browser code. It now also holds back proposals with hidden text.
- [`packages/pipeline/src/pipeline/authoring.py:L1146`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/packages/pipeline/src/pipeline/authoring.py#L1146) gives every staged proposal a review revision. Promotion refuses if the draft, its checks or the live definition changed since.
- [`packages/pipeline/src/pipeline/authoring.py:L1605`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/packages/pipeline/src/pipeline/authoring.py#L1605) says when redaction hid part of a proposal. Studio shows the warning too.
- [`packages/pipeline/src/pipeline/authoring.py:L443`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/packages/pipeline/src/pipeline/authoring.py#L443) keeps a removed and an added line apart in a diff when the file has no final line break.
- [`packages/pipeline/src/pipeline/authoring.py:L1432`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/packages/pipeline/src/pipeline/authoring.py#L1432) refuses to discard a proposal that changed after it was read, when the caller says which version it read.
- [`dashboard/scripts/phone-access.test.mjs:L28`](https://github.com/Reality-Rode/core/blob/feat/phone-approvals/dashboard/scripts/phone-access.test.mjs#L28) runs the real HTTPS server against a scripted authoring service.

## Why

The phone view was read-only, showed one organization and had no sign-in. Approvals change live roles, so opening the full dashboard to the network was not an option. Plain HTTP would let others on the Wi-Fi copy the sign-in.

## Subsystem Impact

Dashboard and proposal authoring.

- Approving on the phone publishes exactly the version that was read. Changes that remove a safeguard, contain hidden text or are still in use need Studio on the computer.
- In Studio, a proposal whose text is partly redacted now shows a warning, and bulk approval holds it back. Before, a proposal could hide instructions behind an unfinished key block.
- The certificate is self-signed, so the phone warns on the first visit. The guide explains the remaining risk.
- The computer's firewall must allow Node on TCP port 5175. This change does not touch firewall rules.

## Verification

On Linux with Node 22 and Python 3.13, level with `main` at 61b3c42 unless noted:

- `npm test` in `dashboard`: 369 passed. `npm run build`: passed.
- `pytest` in `packages/pipeline`: the 260 tests for authoring, run management and export passed. The full suite ran before the last updates from `main`: 3,851 passed, 38 skipped, 8 failed. The same 8 fail in this environment without the change.
- `python -m pipeline.ci_gate`: passed on an earlier version.
- In Chrome at iPhone size, on an earlier version, against the real dashboard and authoring service with two organizations: connect, approve, reject, both kinds of refusal, disconnect and turn off.
- An independent security review found a way to hide text from the phone, a missing team notice, and decisions that outlived a disconnect. These are fixed and covered by tests or the browser run. It found no way past the sign-in. A second review confirmed the fixes and found nothing blocking. Later reviews led to smaller fixes: one address instead of every network, a disconnect or turn-off that holds when the settings can't be saved and across two dashboards of one checkout, a limit on connections from one device, and tests for the address and host checks.
- The 21 phone tests also passed on a Windows PC, on the version before the last update from `main`.

Not tested: a real phone, Safari, and the Windows firewall.
