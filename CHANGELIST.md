## Summary
Adds grouped economics and workflow run views, clearer token usage attribution, worktree-aware usage discovery, explicit workflow run and repository identity handling, and accurate alignment checks for pre-existing dirty files later committed unchanged.

## Changes
- [`dashboard/src/components/TokenLedger.tsx:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/dashboard/src/components/TokenLedger.tsx#L1) — groups usage by feature run and improves token detail display.
- [`dashboard/src/lib/api.ts:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/dashboard/src/lib/api.ts#L1) — exposes workflow run metadata to the dashboard.
- [`dashboard/src/pages/Economics.tsx:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/dashboard/src/pages/Economics.tsx#L1) — organizes economics activity into workflow runs.
- [`dashboard/src/pages/Workflow.tsx:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/dashboard/src/pages/Workflow.tsx#L1) — groups workflow sessions and surfaces run context.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/src/pipeline/dashboard_export.py#L1) — exports grouped run information.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/src/pipeline/git_enforcement.py#L1) — scopes Git alignment baselines to the selected repository.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/src/pipeline/git_enforcement.py#L1) — ignores baseline-dirty files committed with identical bytes while retaining detection of different committed content.
- [`packages/pipeline/src/pipeline/session_hook.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/src/pipeline/session_hook.py#L1) — accepts explicit repository and workflow run identity through session commands.
- [`packages/pipeline/src/pipeline/usage.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/src/pipeline/usage.py#L1) — discovers linked worktree logs and attributes usage to recorded sessions and turns.
- [`packages/pipeline/tests/test_dashboard_v2_export.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/tests/test_dashboard_v2_export.py#L1) — covers export grouping and worktree behavior.
- [`packages/pipeline/tests/test_git_enforcement.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/tests/test_git_enforcement.py#L1) — covers repository-scoped alignment.
- [`packages/pipeline/tests/test_git_enforcement.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/tests/test_git_enforcement.py#L1) — covers unchanged baseline-dirty commits and changed commits with baseline bytes restored.
- [`packages/pipeline/tests/test_session_hook.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/tests/test_session_hook.py#L1) — covers repository and workflow identity across session transitions.
- [`packages/pipeline/tests/test_usage.py:L1`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/packages/pipeline/tests/test_usage.py#L1) — covers linked worktree log discovery and turn attribution.
- [`README.md:L94`](https://github.com/Reality-Rode/core/blob/fix/economics-worktree-telemetry/README.md#L94) — documents consistent `--repo` and `--workflow-run-id` use.

## Why
Shared Python installations and linked worktrees can otherwise resolve the wrong checkout, split a multi-session feature across unrelated dashboard rows, or attribute usage without enough evidence. Explicit identifiers keep collection and alignment scoped to the intended work.

## Subsystem Impact
The pipeline session hooks, Git alignment checks, usage collector, dashboard export, and Economics and Workflow pages are affected. Generated dashboard and session data are excluded from the commit.

## Verification
- `python -m pytest packages/pipeline/tests/test_git_enforcement.py -k 'preexisting_dirty_content_committed_unchanged or different_commit_with_baseline_content_restored'` — 2 passed, 12 deselected.
- Focused pipeline tests reported by the implementation session: 57 passed; one Git enforcement test was intentionally not run because it invokes prohibited `git reset --hard`.
- Dashboard production build reported passed by the implementation session.
- Live checks on both dashboard ports reported passed by the implementation session.
- This PR handoff did not independently rerun those checks.
