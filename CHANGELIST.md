# Changelist

## Summary

P10 introduces Shadowing, an optional Studio interview for role and policy drafts. Owners see one decision at a time, review after a short round and choose exactly what to add. The default path works offline. A configured and probed Codex model is available by explicit choice.

## Changes

- [`docs/roadmap.md:L22`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/docs/roadmap.md#L22) — Track the first onboarding milestone and remaining replay and rollback work.
- [`docs/plans/shadowing.md:L1-L36`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/docs/plans/shadowing.md#L1-L36) — Explain the interview, data boundaries and a director-led evaluation using unseen cases.
- [`docs/ui-spec.md:L31-L33`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/docs/ui-spec.md#L31-L33) — Document the Studio entry point and draft lifecycle.
- [`dashboard/src/pages/Studio.tsx:L298-L339`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/pages/Studio.tsx#L298-L339), [`dashboard/src/pages/Studio.tsx:L649-L665`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/pages/Studio.tsx#L649-L665), [`dashboard/src/pages/Studio.tsx:L952-L1004`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/pages/Studio.tsx#L952-L1004) — Connect to role and policy editors, reject stale drafts and clear stale previews on add or undo.
- [`dashboard/src/components/ShadowInterview.tsx:L1-L367`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/components/ShadowInterview.tsx#L1-L367) — Show one question at a time with skip, back, custom answers and an editable review.
- [`dashboard/src/components/shadowInterview.css:L1-L329`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/components/shadowInterview.css#L1-L329) — Style the responsive dialog, focus states and reduced-motion transitions.
- [`dashboard/src/lib/shadowing.ts:L1-L97`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/lib/shadowing.ts#L1-L97) — Choose unseen follow-ups and apply reviewed examples while preserving the metadata and existing body.
- [`dashboard/src/components/CodexSetup.tsx:L6-L17`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/src/components/CodexSetup.tsx#L6-L17) — Allow the typed Studio client to request scenarios.
- [`dashboard/server/authoringPlugin.ts:L14-L20`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/server/authoringPlugin.ts#L14-L20), [`dashboard/server/authoringPlugin.ts:L378-L385`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/server/authoringPlugin.ts#L378-L385) — Expose the authenticated organization-scoped POST command.
- [`packages/pipeline/src/pipeline/shadow_scenarios.py:L1-L461`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/src/pipeline/shadow_scenarios.py#L1-L461) — Generate local decision cases, select opening topics and supply four synthetic controls.
- [`packages/pipeline/src/pipeline/shadow_interview.py:L1-L249`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/src/pipeline/shadow_interview.py#L1-L249) — Limit model input, exclude retained examples and validate both providers’ suggestions.
- [`packages/pipeline/src/pipeline/drafter.py:L681-L699`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/src/pipeline/drafter.py#L681-L699), [`packages/pipeline/src/pipeline/drafter.py:L757-L765`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/src/pipeline/drafter.py#L757-L765) — Route local and explicit Codex generation separately without opening the knowledge catalog.
- [`packages/pipeline/src/pipeline/export_ui.py:L229-L239`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/src/pipeline/export_ui.py#L229-L239) — Export the controls in default Evals only.
- [`packages/pipeline/tests/test_shadow_scenarios.py:L1-L188`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/tests/test_shadow_scenarios.py#L1-L188) — Exercise topic selection, exceptions, follow-up choices, scope and Evals isolation.
- [`packages/pipeline/tests/test_shadow_interview.py:L1-L211`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/packages/pipeline/tests/test_shadow_interview.py#L1-L211) — Check request boundaries, exact provider input, malformed output and model gating with synthetic data.
- [`dashboard/scripts/shadowing.test.mjs:L1-L68`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/dashboard/scripts/shadowing.test.mjs#L1-L68) — Check adaptive selection, duplicate suppression, metadata preservation and safe preference edits.
- [`.github/workflows/ci.yml:L160-L165`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/.github/workflows/ci.yml#L160-L165) — Run the node tests before the dashboard build.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/role-shadowing/CHANGELIST.md#L1) — Record review scope and verification for this pull request.

## Why

Owners can often explain how they would handle a concrete exception more easily than they can specify every rule up front. Short branching examples make those decisions visible while the owner still has the draft open.

## Subsystem Impact

No background capture or workflow authoring. Interview answers stay in the browser until the owner adds them to the editor. Normal proposal review and promotion still apply. The optional Codex path may send the filtered draft body, target type, ID and brief off device. No new dependencies. Owner agreement on unseen decisions remains to be measured.

## Verification

- 116 passed with `python -B -m pytest -q packages/pipeline/tests/test_shadow_interview.py packages/pipeline/tests/test_shadow_scenarios.py packages/pipeline/tests/test_drafter.py packages/pipeline/tests/test_workflow_provider_api.py packages/pipeline/tests/test_authoring.py`. Codex used a fake connection.
- Six passed with `node --experimental-strip-types --test scripts/shadowing.test.mjs` in dashboard. `npm run build` passed with the bundle-size advisory.
- Chromium exercised local role and policy interviews at 1360×900 and 375×667. Checked branching, Back, custom answers, skipping, early review, editing, Escape, undo and workflow exclusion. A separate dry run verified preview invalidation and suppression of a previously saved trigger. No proposal was staged or promoted.
- `python -B -m pipeline.export_ui` produced four passing synthetic Shadowing checks in default Evals.
