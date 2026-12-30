## Summary

Closes #45. Owners can find roles by tag and edit labels with a keyboard or touch in Studio. Changes stay in a draft until the owner stages and promotes them.

## Changes

- [`dashboard/src/pages/Studio.tsx:L468-L493`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/src/pages/Studio.tsx#L468-L493) filters role cards by name, ID and published tags. [The proposal editor](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/src/pages/Studio.tsx#L1810-L1821) keeps the original role path and provides a way to keep a blocked draft.
- [`dashboard/src/components/RoleTagEditor.tsx:L1-L158`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/src/components/RoleTagEditor.tsx#L1-L158) adds searchable choices, removable chips, clear and cancel actions, and synchronizes the controls with the current Markdown.
- [`dashboard/src/lib/roleTags.ts:L1-L32`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/src/lib/roleTags.ts#L1-L32) matches labels, retains other results when the exact label is already selected, and keeps new role IDs aligned with generated starter text.
- [`dashboard/src/lib/api.ts:L753-L763`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/src/lib/api.ts#L753-L763) requests the selected organization's tag catalog and draft previews.
- [`packages/pipeline/src/pipeline/authoring.py:L135-L373`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/packages/pipeline/src/pipeline/authoring.py#L135-L373) reads active roles and edits display labels using YAML source positions. Shared references retain their values. Preview and staging validate explicit labels. The YAML loader imports its depth limit when needed so isolated Studio runtimes can start.
- [`packages/pipeline/src/pipeline/injector.py:L254-L267`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/packages/pipeline/src/pipeline/injector.py#L254-L267) omits Studio labels from runtime role prompts.
- [`packages/pipeline/tests/test_authoring.py:L769-L1049`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/packages/pipeline/tests/test_authoring.py#L769-L1049) covers role prompts, routing, permissions, organization isolation, promotion, clearing, YAML preservation and active managed runs.
- [`dashboard/scripts/role-tag.test.mjs:L1-L41`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/scripts/role-tag.test.mjs#L1-L41) tests filtering, duplicates, empty labels and changing a starter ID.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/package.json#L8) includes the role tag tests in the dashboard suite.
- [`dashboard/scripts/role-tag-smoke.mjs:L220-L410`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/dashboard/scripts/role-tag-smoke.mjs#L220-L410) exercises the editor in a headless browser against two disposable organizations.
- [`docs/ui-spec.md:L57-L63`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/docs/ui-spec.md#L57-L63) explains how to edit and publish labels.
- [`docs/roadmap.md:L15`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/docs/roadmap.md#L15) records the verification evidence and [milestone 11](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/docs/roadmap.md#L59) lists the remaining collaborative workflow checks.
- [`CHANGELIST.md:L1-L34`](https://github.com/Reality-Rode/core/blob/feat/studio-role-tags-45-g5/CHANGELIST.md#L1-L34) records this change and its verification.

## Why

Role suggestions already use `tags`. Studio reads the distinct labels from that field until the first label edit and then writes `studio_tags`. An explicit empty list keeps a cleared role empty after reload. Routing keywords, allowed knowledge tags, required policies and permissions stay unchanged.

## Subsystem Impact

Studio uses the existing local authoring and proposal flow. Model instructions retain the role body and operational metadata while omitting Studio labels. Promotion waits for dependent work to finish, and the owner can leave the proposal staged. No new dependencies or migrations are required.

## Verification

- From the repository root with local package sources, `python -B -m pytest -q packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_run_management.py packages/pipeline/tests/test_injector.py` passed 109 tests.
- In `packages/pipeline` with local package sources, `python -B -m pytest -q --tb=line tests/test_project_runtime.py` passed all 5 tests after correcting an import that failed in isolated Studio runtimes.
- In `dashboard` with Node 24, `npm ci --no-audit --no-fund`, `npm test` (222 tests) and `npm run build` passed.
- In `dashboard` with a local Python environment and Chromium, `node scripts/role-tag-smoke.mjs` passed. It checked keyboard and touch input, cancellation, source edits, promotion, search after reload, organization separation and retaining a blocked proposal.
- `git diff --check` passed.
