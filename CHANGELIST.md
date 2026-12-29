## Summary

Give every team a consistent way to ask the user for task-specific access to a blocked local folder. Show the policy in Studio and keep access blocked pending explicit approval.

## Changes

- [`README.md:L11`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/README.md#L11) Link the shared guidance from the getting started section.
- [`docs/folder-access.md:L1-L32`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/docs/folder-access.md#L1-L32) Explain consent, refusal, host permissions and the request helper.
- [`packages/pipeline/src/pipeline/folder_access.py:L1-L84`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/folder_access.py#L1-L84) Define the interactive and managed rules and prepare a question without probing the target.
- [`packages/pipeline/src/pipeline/session_hook.py:L397-L398`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/session_hook.py#L397-L398) Include the core rule in role instructions.
- [`packages/pipeline/src/pipeline/session_hook.py:L2829-L2843`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/session_hook.py#L2829-L2843) Prepare a request only after the session, organization and team checks.
- [`packages/pipeline/src/pipeline/workflow_guard.py:L114`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/workflow_guard.py#L114) Include the policy before sealing the managed pack and protect the policy module.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L747-L773`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/workflow_controller.py#L747-L773) Show managed workers the core policy and filter question routes to active recipients.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L860-L868`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/src/pipeline/workflow_controller.py#L860-L868) Return a blocked request to the authorized operator without accepting the assignment.
- [`packages/pipeline/tests/test_folder_access.py:L1-L189`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/packages/pipeline/tests/test_folder_access.py#L1-L189) Exercise the CLI, custom teams, malformed requests, unchanged permissions and a simulated worker question.
- [`dashboard/src/components/FolderAccessPolicy.tsx:L1-L15`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/dashboard/src/components/FolderAccessPolicy.tsx#L1-L15) Explain the core rule and the limits of approval.
- [`dashboard/src/pages/Studio.tsx:L1266`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/dashboard/src/pages/Studio.tsx#L1266) Display the rule separately from the editable catalog.
- [`dashboard/scripts/folder-access.test.mjs:L1-L23`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/dashboard/scripts/folder-access.test.mjs#L1-L23) Check Studio placement and consent guidance.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/feature/folder-access-7d43/dashboard/package.json#L8) Include the new check in the dashboard test command.

## Why

Engineers can encounter a folder they need after a task starts. A precise question lets the user decide without permanently expanding an assignment. Existing permissions continue to cover ordinary in-scope work.

## Subsystem Impact

The session hook prepares a request for the host prompt or chat. Managed workers can relay a question to an active peer or return it to the authorized operator. A request leaves the step unaccepted and grants no access. The shared rule works with custom roles and both starter teams. It uses no organization-specific paths, accounts or settings. Team routing, sandbox permissions and grants stay unchanged.

## Verification

Before integration with main

- `python -B -m pytest packages/pipeline/tests/test_folder_access.py packages/pipeline/tests/test_workflow_guard.py packages/pipeline/tests/test_workflow_controller.py packages/pipeline/tests/test_workflow_references.py -q --tb=short` passed 102 tests.
- In `dashboard`, `npm test` passed 108 tests and `npm run build` passed with Node 24 after `npm ci --include=optional --no-audit --no-fund`.
- The full package run (`python -B -m pytest packages -q --import-mode=importlib --tb=short` with the pipeline tests on PYTHONPATH) was interrupted at 38%. No full-suite result is available.

After integrating main at `f370a26`

- In `dashboard`, `npm test` passed all 154 tests and `npm run build` passed with Node 24.
- Repeating the focused Python command above passed all 102 tests.

After integrating the organization pack update at `2f4ec44`, `node --experimental-strip-types --test scripts/folder-access.test.mjs scripts/organization-pack.test.mjs scripts/pack-transfer.test.mjs` passed in `dashboard`.
