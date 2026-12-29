# Move an organization's teams and active library between Studio installations

## Summary

Choose **All teams → Studio → Export organization pack** in Workflows, Roles or Policies. In the receiving organization, use **Import pack** to review the destination, conflicts and permissions before applying the file. Import preserves existing definitions and adds the incoming teams in one transaction.

## Changes

- [`dashboard/src/pages/Studio.tsx:L1240-L1244`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/src/pages/Studio.tsx#L1240-L1244) Offer organization export alongside import in the desktop organization view.
- [`dashboard/src/components/PackReview.tsx:L168-L175`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/src/components/PackReview.tsx#L168-L175) Name the receiving organization and explain the file limits before preview.
- [`dashboard/src/lib/organizationPack.ts:L20-L52`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/src/lib/organizationPack.ts#L20-L52) Keep the complete version 3 envelope and enforce UTF-8 byte limits with compact JSON fallback.
- [`dashboard/server/authoringPlugin.ts:L522-L523`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/server/authoringPlugin.ts#L522-L523) Allow escaped organization files on the authenticated pack route while retaining limits on other routes.
- [`packages/pipeline/src/pipeline/organization_pack.py:L496-L636`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/packages/pipeline/src/pipeline/organization_pack.py#L496-L636) Export and validate the full active library and team rosters, including standalone definitions. Preserve local policy requirements.
- [`packages/pipeline/src/pipeline/organization_pack.py:L797-L914`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/packages/pipeline/src/pipeline/organization_pack.py#L797-L914) Reserve incoming team IDs, check the combined directory during review and journal the complete roster change.
- [`packages/pipeline/tests/test_organization_transfer.py:L1-L318`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/packages/pipeline/tests/test_organization_transfer.py#L1-L318) Exercise collisions, repeat imports, missing dependencies, private content, numeric budgets, size boundaries and recovery.
- [`dashboard/scripts/organization-pack.test.mjs:L101-L138`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/scripts/organization-pack.test.mjs#L101-L138) Verify the organization file format and keep earlier versions compatible.
- [`dashboard/scripts/pack-transfer.test.mjs:L29-L70`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/dashboard/scripts/pack-transfer.test.mjs#L29-L70) Check scoped route limits and the escaped upload envelope.
- [`docs/organization-packs.md:L1-L24`](https://github.com/Reality-Rode/core/blob/ee3dad419043c7964941a89f05d9fa9a049a0132/docs/organization-packs.md#L1-L24) Explain exporting and merging the active organization into a chosen destination.

## Why

Moving teams one file at a time can miss unassigned roles, workflows and policies. A single preview keeps shared references consistent, including when a destination already uses one of the IDs.

## Subsystem Impact

Studio and local authoring accept version 3 organization packs up to 2 MiB and 512 items. Earlier formats retain their limits. The destination keeps its identity, default workflow, project bindings, grants and completion hooks. Protected policies resolve locally. Private definitions, credentials and run history stay behind. Managed path assignments require separate approval.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_organization_transfer.py packages/pipeline/tests/test_organization_pack.py packages/pipeline/tests/test_pack_transfer.py packages/pipeline/tests/test_pack_workflow.py packages/pipeline/tests/test_team_pack.py --tb=short` passed 65 tests on the final implementation.
- In `dashboard` on Node 24, `npm test` passed all 152 tests and `npm run build` succeeded.
- An isolated Playwright run exported two synthetic teams with three workflows, three roles and two policies. Import preserved a conflicting local role and both teams appeared after reload. Export, preview and apply returned HTTP 200.
- In temporary libraries, the default configuration, both starter libraries and an art organization all round-tripped. A second import preview reused every item.
- During development, `python -B -m pytest -q --tb=line` run from each of the six package directories reported 1,782 passed and one skipped. The focused run above includes the final edge cases added during that run.
- `python -B -m unittest discover -s scripts -p test_publication_guard.py` passed eight tests. `python -B scripts/publication_guard.py range <head-sha> <base-sha>` and `git diff --check origin/main...HEAD` passed.
