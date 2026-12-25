# Changelist

## Summary
Add the `pr-changelist` workflow completion hook, its `policy-pr-changelist` governance policy, and `session_hook` completion/CLI wiring so completed feature-delivery sessions validate `CHANGELIST.md` and open or update the branch PR using `CHANGELIST.md` as the PR body.

## Changes
- [`knowledge/policy-pr-changelist.md:L1-L34`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/knowledge/policy-pr-changelist.md#L1-L34): scaffolded via `pipeline.new_doc` to require the five `CHANGELIST.md` sections (`Summary`, `Changes`, `Why`, `Subsystem Impact`, `Verification`) and clickable GitHub blob file-and-line links (`#Lstart-Lend` / `#L<line>`) so links work both in `CHANGELIST.md` and in PR descriptions.
- [`knowledge/workflows/feature-delivery.md:L17-L21`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/knowledge/workflows/feature-delivery.md#L17-L21): added `on_complete` frontmatter (`hook: pr-changelist`, `changelist: CHANGELIST.md`, `base: main`, `protected_branches: [main, master, exp/staging]`) while keeping the six-role `steps` unchanged.
- [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L1-L441`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/src/pipeline/pr_changelist_hook.py#L1-L441): implemented stdlib-only `run_on_complete` and `validate_changelist_content` with `skipped`, `blocked` (enforcing all 5 required sections, clickable GitHub blob `#L<n>`/`#L<n>-L<m>` links, tracked status, and clean working tree), `error` (unpushed branch), `dry_run`, and live `gh pr view` / `edit` / `create` orchestration using list-form subprocess arguments (never `shell=True`, never pushes or merges).
- [`packages/pipeline/tests/test_pr_changelist_hook.py:L1-L493`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/tests/test_pr_changelist_hook.py#L1-L493): added 37 unit and temp-git-repo E2E tests covering `skipped`, `blocked` (including rejecting bare file-and-line text and accepting valid GitHub blob line links), `error`, `dry_run`, and mocked live PR `create`/`edit`.
- [`packages/pipeline/src/pipeline/session_hook.py:L57-L163`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/src/pipeline/session_hook.py#L57-L163): added `load_workflow_on_complete` (PyYAML when available plus an indented `on_complete:` stdlib fallback parser) and `_execute_completion_hook`.
- [`packages/pipeline/src/pipeline/session_hook.py:L993-L1054`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/src/pipeline/session_hook.py#L993-L1054): updated `handoff_session` to save completed session state first, execute the configured completion hook, and attach `completion_hook` to the JSON response while keeping `ok: true` and exit 0.
- [`packages/pipeline/src/pipeline/session_hook.py:L1207-L1327`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/src/pipeline/session_hook.py#L1207-L1327): added `run_completion_hook_session`, `handoff --dry-run`, and the standalone `completion-hook --session <id> [--dry-run]` CLI subcommand.
- [`packages/pipeline/tests/test_session_hook_completion.py:L1-L247`](https://github.com/Reality-Rode/core/blob/feat/pr-changelist-hook/packages/pipeline/tests/test_session_hook_completion.py#L1-L247): added 5 tests covering 6-step workflow completion E2E, state-saved-before-hook ordering, `handoff --dry-run`, `completion-hook` retry CLI, non-blocking `ok: true` on blocked hooks, and non-PyYAML fallback parsing.

## Why
Feature-delivery PRs previously lacked an automated check ensuring a committed, well-structured `CHANGELIST.md` with clickable GitHub source links existed before opening or updating a PR. Wiring a non-blocking completion hook into `feature-delivery` standardizes PR descriptions while keeping workflow handoffs resilient.

## Subsystem Impact
- **Pipeline / Session Lifecycle (`packages/pipeline`):** adds workflow `on_complete` parsing, safe PR creation/update orchestration, `handoff --dry-run`, and standalone `completion-hook` retry support.
- **Knowledge / Delivery Governance (`knowledge`):** codifies `policy-pr-changelist` and registers the `pr-changelist` hook on `feature-delivery`.

## Verification
- `pytest -q tests` in `packages/pipeline`: `184 passed`
- `pytest -q tests` in `packages/knowledge`: `10 passed`
- `pytest -q tests` in `packages/harness`: `10 passed`
- `pytest -q tests` in `packages/metrics`: `16 passed`
- `pytest -q tests` in `packages/closedloop`: `5 passed`
- `pytest -q tests` in `packages/runtime`: `6 passed`
- `python -B -m pipeline.ci_gate`: `policy case gate PASS`, `injection benchmark GATE PASS` (exit 0)
- `python -B -m pipeline.session_hook completion-hook --session rr-pr-changelist-hook --dry-run`: validated `CHANGELIST.md` and returned `{"status": "error", "reason": "push branch first"}` on the unpushed local branch (exit 0)
