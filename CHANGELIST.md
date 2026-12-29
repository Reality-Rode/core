## Summary

Studio now sets up a dedicated Python interpreter, team routing and a managed `AGENTS.md` section when a new Engineering or Game Dev Studio organization has a local Git checkout.

## Changes

- [`dashboard/scripts/team-setup.test.mjs:L3-L75`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/dashboard/scripts/team-setup.test.mjs#L3-L75) — Check that Studio requests setup for both project starters and handles a partially completed setup.
- [`dashboard/src/components/ProjectInstructions.tsx:L12-L164`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/dashboard/src/components/ProjectInstructions.tsx#L12-L164) — Show the project interpreter, verification command and retry controls while preserving the existing file preview.
- [`dashboard/src/components/TeamDirectories.tsx:L1-L184`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/dashboard/src/components/TeamDirectories.tsx#L1-L184) — Refresh the team mapping after setup and keep unsaved edits visible when assignments change.
- [`dashboard/src/components/TeamSetup.tsx:L31-L185`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/dashboard/src/components/TeamSetup.tsx#L31-L185) — Explain the automatic changes before creation and direct users to the existing organization if a step needs attention.
- [`dashboard/src/lib/api.ts:L624-L628`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/dashboard/src/lib/api.ts#L624-L628) — Request onboarding only for a starter with a checkout and return setup status separately from creation.
- [`docs/ui-spec.md:L29-L77`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/docs/ui-spec.md#L29-L77) — Document live history, interpreter upgrades, project routing and recovery.
- [`packages/pipeline/src/pipeline/project_onboarding.py:L1-L305`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/src/pipeline/project_onboarding.py#L1-L305) — Generate project-specific commands, preserve existing guidance and verify ownership under lock before file changes.
- [`packages/pipeline/src/pipeline/project_runtime.py:L1-L289`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/src/pipeline/project_runtime.py#L1-L289) — Build a private, versioned environment from the installed harness, probe it before publication and refuse altered environments.
- [`packages/pipeline/src/pipeline/team_setup.py:L83-L118`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/src/pipeline/team_setup.py#L83-L118) — Validate the onboarding flag and return actionable setup results after creating the organization.
- [`packages/pipeline/src/pipeline/team_directories.py:L6-L210`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/src/pipeline/team_directories.py#L6-L210) — Assign unclaimed checkout roots without overriding existing routes and share the registry lock with instruction writes.
- [`packages/pipeline/tests/test_automatic_onboarding.py:L1-L200`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/tests/test_automatic_onboarding.py#L1-L200) — Exercise both starters, session recording, stale previews, conflicts and retries in disposable projects.
- [`packages/pipeline/tests/test_project_runtime.py:L1-L119`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/tests/test_project_runtime.py#L1-L119) — Check isolated imports, integrity verification, upgrade handling and cleanup after failed probes.
- [`packages/pipeline/src/pipeline/session_hook.py:L2558-L2561`](https://github.com/Reality-Rode/core/blob/b190a80d99a1ea8e5d720f1b7f9079e808eeaefc/packages/pipeline/src/pipeline/session_hook.py#L2558-L2561) — Stop a dedicated interpreter from silently recording under another organization after its assignment changes.

## Why

A project chat previously needed manual interpreter and package-path configuration to find the same session hook as Studio. The generated commands now work from the checkout and keep local session records in the assigned organization.

## Subsystem Impact

The client uses the installed Studio harness and dependencies. Its private environment lives outside the checkout. Existing organizations retain their current setup until the owner requests a change. Organizations without a checkout skip setup. Managed runs and document grants remain separate.

## Verification

Ran on Windows against the isolated feature commit with the six workspace package sources on the Python import path.

- `python -B -m pytest packages/pipeline/tests/test_project_runtime.py packages/pipeline/tests/test_automatic_onboarding.py packages/pipeline/tests/test_project_onboarding.py packages/pipeline/tests/test_team_setup.py packages/pipeline/tests/test_team_directories.py packages/pipeline/tests/test_session_hook.py -q --tb=short --disable-warnings` passed all 69 tests.
- From `dashboard`, `npm ci --prefer-offline --include=optional --no-audit --no-fund --ignore-scripts` installed the locked dependencies. `npm test` passed all 91 tests and `npm run build` completed with warnings.
- `git diff --cached --check` passed.
