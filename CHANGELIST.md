## Summary

Keep unsaved Studio edits when the owner opens another document, changes team or organization, leaves Studio, reloads or updates the dashboard. Closes [#129](https://github.com/Reality-Rode/core/issues/129).

## Changes

- [`dashboard/src/lib/studioDrafts.ts:L85-L177`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/lib/studioDrafts.ts#L85-L177) stores each draft in this browser as the owner types, separately for each organization, document type, document and editing visit. Drafts expire 30 days after the last change. If the browser refuses to save, the draft stays in the page and the browser asks before the page unloads.
- [`dashboard/src/components/StudioDrafts.tsx:L1-L95`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/components/StudioDrafts.tsx#L1-L95) lists unsaved edits and offers **Restore** or **Discard**. If the published document changed, it shows both versions before the choice.
- [`dashboard/src/pages/Studio.tsx:L504-L512`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/pages/Studio.tsx#L504-L512) saves edits, and [`dashboard/src/pages/Studio.tsx:L872-L894`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/pages/Studio.tsx#L872-L894) restores or discards them. Nothing is restored silently. [`dashboard/src/pages/Studio.tsx:L1071-L1075`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/pages/Studio.tsx#L1071-L1075) clears the draft once it is staged.
- [`dashboard/src/components/WorkflowEditor.tsx:L61`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/components/WorkflowEditor.tsx#L61) and [`dashboard/src/components/WorkflowSetup.tsx:L114`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/components/WorkflowSetup.tsx#L114) also keep edits still open in the visual editor and workflow settings that were typed but not applied.
- [`dashboard/src/components/shell.tsx:L92-L94`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/src/components/shell.tsx#L92-L94) makes the **Update Dashboard** question say whether Studio edits are kept.
- [`dashboard/scripts/studio-drafts-smoke.mjs:L1-L272`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/scripts/studio-drafts-smoke.mjs#L1-L272) is a browser test in two disposable organizations. It shares its setup with the role tag test through [`dashboard/scripts/studio-smoke-host.mjs:L1-L201`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/scripts/studio-smoke-host.mjs#L1-L201), which now also runs on Linux.
- [`dashboard/scripts/studio-drafts.test.mjs:L1-L117`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/dashboard/scripts/studio-drafts.test.mjs#L1-L117) tests the storage rules.
- [`docs/ui-spec.md:L133`](https://github.com/Reality-Rode/core/blob/feat/studio-unsaved-edits-129/docs/ui-spec.md#L133) describes the behavior and its limits.

## Why

The editor kept drafts only in memory, so opening another document or leaving the page dropped them without a warning.

## Subsystem Impact

Dashboard only. No server, pipeline or stored record changes. Drafts are ordinary browser data, readable by anyone who uses the same browser profile. The read-only view stores nothing. Guides and Organization Manager prompts are not included.

## Verification

- The new browser test failed on `main` at `4866f1e`, where the edits were gone, and passes with this change. It covers opening another document, leaving Studio, reloading, switching team and organization, **Update Dashboard** (with the update service replaced), restore, discard, staging, a changed published document, blocked storage, the read-only view, and policy, role, workflow, eval and summary edits.
- It restores a draft by keyboard, and takes the version comparison through light and dark themes. Screenshots of both were checked by eye.
- The existing role tag browser test passed.
- All 312 dashboard tests, the type check and the build passed.

The browser tests ran in headless Chrome on Linux and are not part of GitHub's checks. Not run: Edge or Windows, and an agent-generated draft in the browser.
