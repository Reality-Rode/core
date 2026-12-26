# Session git enforcement, bounded rework, and PR base/title resolution

## Summary
Replace text-only `edit-code` guessing in `session_hook` with git-backed file-change and `assigned_paths` enforcement, add a bounded `rework` subcommand for tester/reviewer/security-reviewer roles, improve `pr_changelist_hook` title derivation and stacked PR base detection, and export a live dashboard eval row verifying both capabilities.

## Changes
- Added git-backed snapshot, diff, runtime-path exclusion, path-allowlist matching, and turn enforcement in [`packages/pipeline/src/pipeline/git_enforcement.py:L1-L264`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/src/pipeline/git_enforcement.py#L1-L264). Both `git diff --name-only` calls in `changed_since` pass `--no-renames` so a committed `git mv` reports both the source and destination paths.
- Added unit tests for dirty/untracked/renamed/committed diffs, HEAD resets, runtime-path exclusion, Windows/POSIX allowlist patterns, non-git/no-baseline fallback, and committed-rename regressions for `edit-code` and `assigned_paths` in [`packages/pipeline/tests/test_git_enforcement.py:L1-L226`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/tests/test_git_enforcement.py#L1-L226).
- Added 3-tier PR title derivation with 72-character word-boundary capping, 4-level PR base resolution with ambiguous-ancestor fallback, and `base_override`/`base_source` reporting in [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L135-L639`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/src/pipeline/pr_changelist_hook.py#L135-L639).
- Added unit tests covering all title fallbacks, word-boundary truncation, and all four base-resolution priorities in [`packages/pipeline/tests/test_pr_changelist_hook.py:L499-L589`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/tests/test_pr_changelist_hook.py#L499-L589).
- Wired `git_baseline`, `assigned_paths`, `last_git_check`, `--assigned-paths`, `--no-git-check`, `--check-git`, `--base`, and the bounded `rework` subcommand into [`packages/pipeline/src/pipeline/session_hook.py:L23-L1627`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/src/pipeline/session_hook.py#L23-L1627). `admit` and `switch` preserve an existing `git_baseline` and snapshot only when it is missing; the baseline is reset only on `handoff` and `rework`.
- Added session git-enforcement tests covering clean planner turns, dirty planner violations, `assigned_paths` enforcement, runtime-only writes, `--check-git`, `--no-git-check`, `--base` wiring, and regression checks that re-running `admit` or `switch` cannot launder forbidden `edit-code` or out-of-scope `assigned_paths` edits in [`packages/pipeline/tests/test_session_hook_enforcement.py:L1-L359`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/tests/test_session_hook_enforcement.py#L1-L359).
- Added bounded `rework` tests covering allowed verification/review roles, rejected non-review roles (exit 1), baseline reset, and full rework-to-forward progression in [`packages/pipeline/tests/test_session_hook_rework.py:L1-L158`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/tests/test_session_hook_rework.py#L1-L158).
- Registered the `session-enforcement: git check + rework available` dashboard eval and trace in [`packages/pipeline/src/pipeline/role_injection_export.py:L466-L524`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/src/pipeline/role_injection_export.py#L466-L524).
- Added eval and temp-directory `export_ui` verification tests in [`packages/pipeline/tests/test_session_enforcement_eval.py:L1-L44`](https://github.com/Reality-Rode/core/blob/feat/session-enforcement/packages/pipeline/tests/test_session_enforcement_eval.py#L1-L44).

## Why
- Text-only `edit-code` scoring caused false positives when read-only roles (such as `role-planner`) cited filenames or fix descriptions in clean repositories, and could not detect out-of-scope edits outside an implementer's `assigned_paths`.
- Verification and review roles needed a safe, auditable `rework` transition back to `role-implementer` without manually rewinding session state.
- Stacked feature branches needed deterministic PR base detection (`--base`, `branch.<cur>.rr-base`, unique closest ancestor, or config default) and clean word-bounded PR titles.

## Subsystem Impact
- **Pipeline / Session Enforcement (`packages/pipeline`):** `session_hook` snapshots git state when a session has no `git_baseline`, preserves that baseline across re-admit and re-switch, resets it only on `handoff` and `rework`, enforces `edit-code` and `assigned_paths` against actual non-runtime git diffs when active, and supports bounded `rework` from `role-tester`, `role-reviewer`, and `role-security-reviewer`. `alignment.py` is untouched.
- **Pipeline / PR Completion Hook (`packages/pipeline`):** `pr_changelist_hook` resolves PR titles and stacked PR base branches deterministically and reports `base_source` in hook output.
- **Pipeline / Dashboard Evals (`packages/pipeline`):** `role_injection_export` emits the `session-enforcement: git check + rework available` eval row and trace; `dashboard/public/data/*` remains untouched in git.

## Verification
- `pytest --import-mode=importlib -q packages/pipeline/tests`: `224 passed` (+31 new tests across `test_git_enforcement.py`, `test_pr_changelist_hook.py`, `test_session_hook_enforcement.py`, `test_session_hook_rework.py`, and `test_session_enforcement_eval.py`)
- `pytest --import-mode=importlib -q packages/knowledge/tests`: `10 passed`
- `pytest --import-mode=importlib -q packages/harness/tests`: `10 passed`
- `pytest --import-mode=importlib -q packages/metrics/tests`: `16 passed`
- `pytest --import-mode=importlib -q packages/closedloop/tests`: `5 passed`
- `pytest --import-mode=importlib -q packages/runtime/tests`: `6 passed`
- `python -B -m pipeline.ci_gate`: `policy case gate PASS`, `injection benchmark GATE PASS` (exit 0)
- `export_ui(<temp_dir>)`: `evals.json` contains passing `session-enforcement: git check + rework available` (`passed: true`, `faults: []`) while `dashboard/public/data/*` remains untouched
- `validate_changelist_content(CHANGELIST.md)`: `[]`
