## Summary

Select several staged proposals in Studio, review them in one place and approve or discard them together.

## Changes

- [`dashboard/src/pages/Studio.tsx:L641`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/src/pages/Studio.tsx#L641) adds checkboxes to staged rows, a select-all box and the action bar. Opening a single proposal works as before.
- [`dashboard/src/components/BulkProposals.tsx:L43`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/src/components/BulkProposals.tsx#L43) shows each selected proposal with its warnings, test results and diff, then approves or discards one at a time. Failures appear beside the proposal and the rest continue. **Stop** leaves the remaining proposals staged.
- [`dashboard/src/lib/bulkProposals.ts:L37`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/src/lib/bulkProposals.ts#L37) holds back a proposal that removes a safeguard, is used by an open run or session, has a review error or replaces the same document as another selected proposal.
- [`dashboard/src/lib/bulkProposals.ts:L71`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/src/lib/bulkProposals.ts#L71) decides whether a proposal can still be approved after an earlier approval edited the same file.
- [`dashboard/src/lib/bulkProposals.ts:L17`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/src/lib/bulkProposals.ts#L17) moves the existing approval calls into one function shared by the single and combined reviews.
- [`dashboard/scripts/bulk-proposals.test.mjs:L1`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/dashboard/scripts/bulk-proposals.test.mjs#L1) covers these rules. [`docs/ui-spec.md:L175`](https://github.com/Reality-Rode/core/blob/feat/studio-bulk-proposals-e61c/docs/ui-spec.md#L175) documents the feature.

## Why

Proposals could only be handled one at a time. Several rules for one role made this slower, because each approval edits that role's file and makes the next open review out of date.

**Please check this choice.** When an earlier approval in the same batch edits a shared file, Studio loads the next proposal again and approves the new revision without asking a second time. It does so only when the proposed text, role assignments and proposal record are unchanged, no new check fails, no warning is new except the expected notice that the role changed, and every added or removed line was already in the reviewed diff. Otherwise the proposal is held back. After a refused approval, later proposals keep the revision that was reviewed, so an edit made outside the batch is still refused.

## Subsystem Impact

Studio's proposal review in the dashboard. The authoring service, its endpoints and its approval checks are unchanged. Refining, and choosing a team for a workflow, stay in the single proposal view.

## Verification

- `npm test` and `npm run build` in `dashboard` pass.
- In a browser with a disposable organization and synthetic proposals, five selected proposals were published in one action. Four of them edited the same role, and the role kept all four rules.
- After the synthetic role was edited behind an open review, all selected approvals were refused. **Check again** loaded the new version and they could then be approved.
- In the same organization, two versions of one policy and a proposal that weakened a role were held back. **Stop** during a discard left the second proposal staged. The review was also checked at phone width.
