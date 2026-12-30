## Summary
Show Organization Manager in Studio for every existing and new organization. Owners can draft a role, policy or workflow for review without adding a delivery step.

## Changes
- [dashboard/src/pages/Studio.tsx](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/dashboard/src/pages/Studio.tsx#L1173) Connect the built-in role to the current Studio scope and draft form.
- [dashboard/src/components/OrganizationManager.tsx](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/dashboard/src/components/OrganizationManager.tsx#L1) Show the role and draft action, including read-only and busy states.
- [dashboard/scripts/organization-manager.test.mjs](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/dashboard/scripts/organization-manager.test.mjs#L7) Render the panel for three scopes and check permissions.
- [dashboard/package.json](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/dashboard/package.json#L8) Include the panel test in the dashboard suite.
- [packages/pipeline/src/pipeline/drafter.py](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/packages/pipeline/src/pipeline/drafter.py#L878) Apply manager guidance to managed drafts and refinements.
- [packages/pipeline/src/pipeline/manager_session.py](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/packages/pipeline/src/pipeline/manager_session.py#L15) Define the proposal-only Studio instructions beside the chat role.
- [packages/pipeline/tests/test_drafter.py](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/packages/pipeline/tests/test_drafter.py#L1) Check scope, task separation and workflow instructions for nine combinations.
- [docs/organization-manager.md](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/docs/organization-manager.md#L1) Explain Studio drafting and project chat access.
- [CHANGELIST.md](https://github.com/Reality-Rode/core/blob/feat/studio-manager-30c/CHANGELIST.md#L1) Record this change and its verification.

## Why
The project chat role was hard to discover and required an assigned checkout. Studio already supplies the organization and the proposal review process.

## Subsystem Impact
The built-in role uses the existing Studio provider and approval controls. No roster, template, project access or stored organization changes are required. External project chats still require an assigned folder. Read-only views cannot start a draft.

## Verification
- 179 dashboard tests passed, including the new panel test.
- TypeScript checking and the Vite production build passed.
- 67 Python tests passed across drafter, manager session, organization manager and startup cost suites. Provider tests use simulated turns.
