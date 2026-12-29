## Summary

Project owners can review a versioned RealityRode section before adding it to AGENTS.md. Operators can approve committed documents for one worker attempt in Studio and revoke that approval later.

## Changes

- [`dashboard/package.json:L8-L34`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/package.json#L8-L34) Register the onboarding middleware tests.
- [`dashboard/scripts/onboarding-server.test.mjs:L1-L38`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/scripts/onboarding-server.test.mjs#L1-L38) Check that anonymous, cross-origin, unscoped and LAN requests are refused.
- [`dashboard/scripts/studio-scope.test.mjs:L4-L80`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/scripts/studio-scope.test.mjs#L4-L80) Exercise exact filename handling, approval selection and team boundaries.
- [`dashboard/server/authoringPlugin.ts:L18-L528`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/server/authoringPlugin.ts#L18-L528) Expose the two scoped operations through local authoring.
- [`dashboard/src/components/CodexSetup.tsx:L17-L306`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/CodexSetup.tsx#L17-L306) Send typed onboarding and document requests.
- [`dashboard/src/components/ProjectInstructions.tsx:L1-L145`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/ProjectInstructions.tsx#L1-L145) Offer project instructions in the local team settings.
- [`dashboard/src/components/TeamDirectories.tsx:L4-L154`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/TeamDirectories.tsx#L4-L154) Link project owners to onboarding after team creation.
- [`dashboard/src/components/TeamExplorer.tsx:L10-L285`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/TeamExplorer.tsx#L10-L285) Accept a project checkout for software and game starters.
- [`dashboard/src/components/TeamSetup.tsx:L62-L172`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/TeamSetup.tsx#L62-L172) Preview instructions, show local client settings and require consent for each edit.
- [`dashboard/src/components/WorkflowDocuments.tsx:L1-L230`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/WorkflowDocuments.tsx#L1-L230) Review a specific assignment and list or revoke stored approvals.
- [`dashboard/src/components/WorkflowSetup.tsx:L5-L434`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/components/WorkflowSetup.tsx#L5-L434) Connect started and existing runs to document access.
- [`dashboard/src/lib/workflowDocuments.ts:L1-L54`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/lib/workflowDocuments.ts#L1-L54) Keep requested paths exact and filter stored decisions by scope.
- [`dashboard/src/pages/Studio.tsx:L307-L1672`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/dashboard/src/pages/Studio.tsx#L307-L1672) Expose document controls for existing runs without starting another run.
- [`docs/managed-project-reads.md:L5-L83`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/docs/managed-project-reads.md#L5-L83) Explain file selection, disclosure and revocation.
- [`docs/ui-spec.md:L67-L140`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/docs/ui-spec.md#L67-L140) Document project setup and safe instruction management.
- [`packages/pipeline/src/pipeline/drafter.py:L800-L962`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/src/pipeline/drafter.py#L800-L962) Route Studio requests through the organization-bound backend.
- [`packages/pipeline/src/pipeline/project_onboarding.py:L1-L218`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/src/pipeline/project_onboarding.py#L1-L218) Manage a versioned section while preserving unrelated bytes and file permissions.
- [`packages/pipeline/src/pipeline/studio_documents.py:L1-L395`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/src/pipeline/studio_documents.py#L1-L395) Bind reviewed committed files to the next assignment in private operator storage.
- [`packages/pipeline/src/pipeline/workflow_access.py:L245-L311`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/src/pipeline/workflow_access.py#L245-L311) Enforce Studio grants alongside manual grants at delivery.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L325-L1223`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/src/pipeline/workflow_controller.py#L325-L1223) Allow a read-only drift check during approval without revoking a run.
- [`packages/pipeline/tests/test_project_onboarding.py:L1-L179`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/tests/test_project_onboarding.py#L1-L179) Test both starters, file preservation, stale previews and permissions.
- [`packages/pipeline/tests/test_studio_documents.py:L1-L278`](https://github.com/Reality-Rode/core/blob/e62ef9ee8ba48979ff775d1d28421895ed1b7be4/packages/pipeline/tests/test_studio_documents.py#L1-L278) Exercise approval, expiry, drift, legacy teams, broker delivery and revocation.

## Why

A project can use a different interpreter from the installed harness. Showing local setup values helps owners connect chat clients without sharing machine settings in the repository. Explicit document review lets operators control what a provider receives without manually editing the rollout file for each assignment.

## Subsystem Impact

Both the software and game starters use the same portable instructions. Local authoring checks the organization, checkout, permissions and file version. The managed broker rechecks the team, worker, model, attempt, expiry and committed selection. The read-only preview leaves mismatched runs intact. No new dependencies are required.

## Verification

- `python -B -m pytest -q --tb=short packages/pipeline/tests/test_project_onboarding.py packages/pipeline/tests/test_studio_documents.py packages/pipeline/tests/test_workflow_references.py packages/pipeline/tests/test_workflow_access.py` passed all 70 tests on the updated base.
- In `dashboard`, `npm ci --prefer-offline --include=optional --no-audit --no-fund --ignore-scripts`, `npm test` and `npm run build` passed on Node 24. All 90 tests passed. Vite reported a chunk size warning.
- `git diff --cached --check` passed. Synthetic browser checks exercised both controls at 390 and 1200 pixels. The Windows permissions test verified explicit and inherited access.
- Earlier package runs in the shared development checkout reported two local configuration failures. Both passed in isolation with the product sources.
