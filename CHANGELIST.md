## Summary

Studio identifies the runs and sessions that depend on a staged change. Local owners can inspect and cancel a stuck direct session from Run history while preserving its recorded history.

Closes #79

## Changes

- [`dashboard/scripts/execution.test.mjs:L130-L140`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/scripts/execution.test.mjs#L130-L140) Cover cancelled sessions in workflow execution views.
- [`dashboard/scripts/run-management.test.mjs:L72-L260`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/scripts/run-management.test.mjs#L72-L260) Cover authorization, scoped requests, blocker results and session references.
- [`dashboard/scripts/watchdog.test.mjs:L140-L152`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/scripts/watchdog.test.mjs#L140-L152) Keep cancelled sessions in history and clear them from active alerts.
- [`dashboard/server/authoringPlugin.ts:L560-L570`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/server/authoringPlugin.ts#L560-L570) Expose session controls through the authenticated owner bridge.
- [`dashboard/src/components/RunControls.tsx:L44-L54`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/components/RunControls.tsx#L44-L54) Load confirmed session and run dependencies for staged proposals.
- [`dashboard/src/components/SessionControls.tsx:L15-L124`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/components/SessionControls.tsx#L15-L124) List scoped open sessions and require confirmation before cancellation.
- [`dashboard/src/components/WatchdogPanel.tsx:L31-L55`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/components/WatchdogPanel.tsx#L31-L55) Display cancelled sessions in Watchdog history.
- [`dashboard/src/lib/api.ts:L827-L893`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/lib/api.ts#L827-L893) Validate and scope proposal checks and session control requests.
- [`dashboard/src/lib/execution.ts:L127-L177`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/lib/execution.ts#L127-L177) Project cancelled sessions as a terminal outcome.
- [`dashboard/src/lib/runControls.ts:L15-L17`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/lib/runControls.ts#L15-L17) Require verified, clear blocker results before promotion.
- [`dashboard/src/lib/sessionControls.ts:L1-L10`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/lib/sessionControls.ts#L1-L10) Filter sessions and resolve the selected reference.
- [`dashboard/src/lib/watchdog.ts:L58-L81`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/lib/watchdog.ts#L58-L81) Treat cancelled sessions as terminal when computing active Watchdog alerts.
- [`dashboard/src/pages/Studio.tsx:L1758-L1789`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/pages/Studio.tsx#L1758-L1789) Explain blockers and link from a proposal to the affected session.
- [`dashboard/src/pages/Workflow.tsx:L372-L378`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/dashboard/src/pages/Workflow.tsx#L372-L378) Open session controls from Run history and honor a scoped deep link.
- [`docs/managed-run-recovery.md:L1-L38`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/docs/managed-run-recovery.md#L1-L38) Document proposal blockers and direct session and managed run recovery.
- [`docs/roadmap.md:L58`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/docs/roadmap.md#L58) Record regression evidence for organization authoring.
- [`docs/ui-spec.md:L55-L56`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/docs/ui-spec.md#L55-L56) Describe scoped owner session controls in Run history.
- [`packages/pipeline/src/pipeline/authoring.py:L974-L977`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/authoring.py#L974-L977) Serialize ordinary promotion with direct session mutations.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L462-L499`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/dashboard_export.py#L462-L499) Export cancellation and preserve session and step history.
- [`packages/pipeline/src/pipeline/organization_manager.py:L374-L389`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/organization_manager.py#L374-L389) Use the same lock order for owner-approved manager proposals.
- [`packages/pipeline/src/pipeline/run_management.py:L61-L210`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/run_management.py#L61-L210) Check saved and current dependencies for affected work and report lookup failures separately.
- [`packages/pipeline/src/pipeline/session_hook.py:L711-L836`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/session_hook.py#L711-L836) Guard direct mutations after cancellation, recheck the original directory routing inputs under the lock, and return only status flags when showing a cancelled session.
- [`packages/pipeline/src/pipeline/session_management.py:L27-L300`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/session_management.py#L27-L300) Resolve and cancel a current direct session within its authorized organization and team. Retry a read when a concurrent update replaces the record.
- [`packages/pipeline/src/pipeline/watchdog_profiles.py:L126-L143`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/src/pipeline/watchdog_profiles.py#L126-L143) Report cancelled sessions as terminal.
- [`packages/pipeline/tests/test_assignment_blockers.py:L65-L193`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/tests/test_assignment_blockers.py#L65-L193) Reproduce false blockers and verify dependent work, recovery, reload and scope with disposable teams.
- [`packages/pipeline/tests/test_session_management.py:L42-L278`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/packages/pipeline/tests/test_session_management.py#L42-L278) Verify authorization, nested directory routing, stale requests, concurrent replacement, preserved history and the minimal cancelled-session response.
- [`CHANGELIST.md:L1-L5`](https://github.com/Reality-Rode/core/blob/fix/session-blockers-79/CHANGELIST.md#L1-L5) Record the scope and verification for this change.

## Why

The proposal check parsed every workflow definition. A future-dated workflow with an unsupported schema caused the dependency lookup to fail for both a staged workflow and a staged role. The reported open-session wording was not reproduced. The corrected check resolves membership for relevant active managed runs and looks for specific active assignments in direct sessions.

## Subsystem Impact

Studio distinguishes confirmed blockers from failed lookups and shows the workflow, session or run involved. Existing managed operator authorization and pinned dependencies still apply. The local owner can cancel a direct session with a current revision and explicit confirmation. Its history remains available, and external work that already started may still finish. Linking a live workflow derives team roles from its steps and preserves existing assignments.

## Verification

- `python -B -m pytest -p no:cacheprovider -q packages/pipeline/tests/test_assignment_blockers.py packages/pipeline/tests/test_session_management.py packages/pipeline/tests/test_run_management.py --tb=short packages/pipeline/tests/test_session_feedback.py` passed 36 tests, including the original directory route test and a new nested directory regression.
- During development, `python -B -m pytest -p no:cacheprovider -q --tb=line` ran with explicit package test directories or pipeline test-file lists. All 12 pipeline groups and five sibling suites passed, with one skip. Two groups passed on rerun after interim assignment fixture and Watchdog failures. These runs preceded the final directory route check.
- The initial CI run failed `test_session_feedback.py::test_directory_route_binding`. The lock-time route check matched the registered parent directory instead of the original invocation directory or explicit repository. [Initial CI run](https://github.com/Reality-Rode/core/actions/runs/52686081458)
- `python -B -m pipeline.ci_gate` passed the policy and injection gates.
- In `dashboard`, `npm ci --ignore-scripts --no-fund --no-audit --prefer-offline` completed and `npm test` passed 209 tests. `npm run build -- --logLevel warn` passed under Node 24 with the existing Vite configuration warning.
- An isolated Edge check with synthetic data verified the deep link, declined and confirmed cancellation, and the stale link after reload.
- `git diff --check` passed.
