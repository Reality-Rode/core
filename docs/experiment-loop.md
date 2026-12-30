# Continuous Hypothesis-Driven Experimentation Loop Harness

## Paired behavioral trials

Use the review campaign to test whether one instruction change helps a worker
meet a concrete requirement. The existing injection campaign below retains
its own staging and publication rules. Behavioral trials never write live
instructions, change a workflow, merge a branch or open a PR.

### Prepare a comparison

1. Use a trusted checkout and the selected organization's reviewed
   [development cases](review-cases.md). Confirm that the checker rejects
   the broken output and accepts the correction. The runner includes every
   approved development case and the shared synthetic controls.
2. Write a hypothesis JSON file using the existing registry schema. Select
   one installed Markdown document in `write_paths`, relative to that
   organization's root. Copy the document to an isolated candidate file.
   Change its instructions, preserving metadata and authority. For a legacy
   workflow, an additional step may be inserted without removing or
   reordering existing roles. Select a role after the changed handoff.
3. Have the operator approve the actual role packs and all worker-visible
   inputs for use with the configured provider. The CLI sends these to
   Codex through the reviewed runner. Use synthetic inputs by default.
   A role or policy pair can use up to twelve model calls including retries and
   independent reviews. Workflow trials can use six calls per step per arm.
   Estimate the cost before starting.

Example hypothesis for a development checkout

```json
{
  "id": "pending-write-evidence",
  "family": "acceptance",
  "title": "Check critical criteria before handoff",
  "rationale": "A duplicate submission was missed",
  "target_case_ids": ["save-duplicate-write", "save-transition-table"],
  "approach": "Require one observed result per critical criterion",
  "write_paths": ["knowledge/roles/role-implementer.md"],
  "parent_staging_sha": "replace-with-the-reviewed-base-revision"
}
```

### Run and interpret

From the checkout, set `$model` to the approved Codex model and
`$spec` and `$candidate` to those two files. Freeze the confirmation suite
before development. Retain the digest for this comparison. Use the same
trusted checkout for both commands.

```powershell
$frozen = python -B -m pipeline.experiment_loop freeze-review
$trial = @('--org','default','--spec',$spec,'--candidate',$candidate,'--model',$model,
  '--role','role-implementer','--workflow','feature-delivery','--repeats','3',
  '--holdout-digest',$frozen,'--approved-inputs')
python -B -m pipeline.experiment_runner review-dev @trial
```

Only after reviewing an eligible result, run the confirmation command.

```powershell
python -B -m pipeline.experiment_loop promote-review @trial
```

The runner constructs temporary knowledge trees, exercises the actual legacy
handoffs with a fixed synthetic brief, and compares the resulting role packs.
For workflow comparisons, each preceding worker must forward the actual case
brief and fixture as JSON. The runner checks the entire handoff and requires
independent approval before sending it to the next role. A dropped requirement
fails the attempt. This tests preservation of requirements through handoffs.
It does not measure the quality of an open-ended plan or production code.
Unchanged packs, failing mandatory injection checks or newly regressed
development checks stop the comparison. Managed rollout, production tool use
and end-to-end project builds are outside this bounded JSON trial.

Both arms see the same inputs in fresh calls at the same initial effort.
The first deterministic grade measures prevention. Subsequent verification,
reviewer approval, retries, tokens, estimated cost when priced and elapsed
time are separate observations. A candidate needs at least two repetitions,
more wins than losses overall and on the target, no new high misses or
unnecessary returns on clean controls, valid independent review receipts,
and no decrease in eventual approvals. A single repetition is exploratory.
Small differences warrant additional evidence.

The controller checks the identical development binding before reserving
one of six confirmation attempts in the organization's local
`data/experiments/review-campaign.sqlite3`. Interrupted attempts count.
The reserved cases and checker must match the predeclared digest. Changing
the scorer or reviewed runner invalidates the development binding.
These checked-in synthetic cases are visible to repository readers. They
exercise the mechanism. Use independently authored unseen cases and
operator-controlled storage for a blind study. The ledger does not enforce
a budget across copied checkouts or against an operator who edits it.

Refresh the dashboard to see aggregate comparisons under Changes tested.
Review the exact tested revision in Studio before promotion. Compare
new first-review results and coverage in the same team and time window.
Revert through a reviewed proposal if severe misses increase.

## Injection campaign

This document defines the operating contract, isolation rules, gates, and publishing workflow for the Reality Rode experimentation loop harness. `<root>` is the folder that contains your primary checkout, `<root>\core`.

This contract covers injection hypothesis campaigns. The [studio trials](plans/studio-benchmarks.md) and [startup comparisons](plans/startup-benchmark-plan.md) are separate proposals. When all development cases already pass, the strict improvement requirement cannot be met on that frozen set. Extend coverage in a separate review before starting a new campaign.

## Core Principles & Dev-Only Iteration Rules

1. **Primary checkout stays untouched on `main`:**
   - `experiment_runner.py init` creates a dedicated staging worktree at `<root>\worktrees\staging` on branch `exp/staging` forked from `origin/main`.
   - Each candidate hypothesis runs in its own worktree at `<root>\worktrees\<id>` on branch `exp/<id>` forked from the current `exp/staging` tip.
2. **Shared state lives in the primary checkout:**
   - Both the primary checkout and every linked worktree resolve shared experiment state via:
     ```powershell
     git -C <any-wt> rev-parse --path-format=absolute --git-common-dir
     ```
   - The resolved directory is always `<primary-checkout>\data\experiments\` (`<root>\core\data\experiments\{campaign.json,registry.jsonl}`), which is gitignored under `data/experiments/`.
3. **Strict dev-only iteration:**
   - During hypothesis implementation and dev evaluation, agents use ONLY `pipeline.experiment_runner` (`init`, `start`, `eval-dev`, `gate-dev`) and `pipeline.injection_benchmark --split dev`.
   - `experiment_runner.py` never evaluates holdout cases, never runs `ci_gate` or `export_ui`, and never mutates `holdout_queries_used`.
4. **Session isolation:**
   - Always pass global `--worktree <wt> --experiment-id <id>` before the subcommand when invoking `pipeline.session_hook` inside an experiment worktree so session state and run logs write exclusively under `<wt>\data\experiments\sessions\`.

## Forbidden Commands & Files During Iteration

During dev iteration inside an experiment worktree, do **NOT** run or touch:
- `python -B -m pipeline.injection_benchmark --split holdout` (or default `--split all`)
- `python -B -m pipeline.ci_gate`
- `python -B -m pipeline.export_ui`
- Tracked `data/role-runs.jsonl` or `data/role-sessions/*.json`
- Tracked `dashboard/public/data/*.json` or `dashboard/public/data/*.jsonl`
- Any file outside the hypothesis's declared `write_paths`

## Worktree Python Environment (6-Package `PYTHONPATH`)

Always invoke the core virtualenv Python with `-B` and an explicit 6-package `PYTHONPATH` pointing into the target worktree `<wt>`:

```powershell
$env:PYTHONPATH = "<wt>\packages\pipeline\src;<wt>\packages\knowledge\src;<wt>\packages\harness\src;<wt>\packages\metrics\src;<wt>\packages\closedloop\src;<wt>\packages\runtime\src"
& "<root>\core\.venv\Scripts\python.exe" -B -m pipeline.injection_benchmark --split dev --json
```

## Exact Dev-Gate `pytest` Command

`experiment_runner.py gate-dev` verifies:
1. Every Tier 1 development case passes and the split is nonempty. Use the [actual suite totals](injection-benchmark.md).
2. Tier 2 and Tier 3 dev scores are non-decreasing vs. the `exp/staging` baseline, with at least one strictly rising.
3. Git diff / commits are strictly inside `hypothesis.write_paths`.
4. Per-package dev-gate `pytest` passes:
   - For `packages/pipeline`:
     ```powershell
     pytest -q --deselect tests/test_injection_benchmark.py::test_real_suite_invariants_and_non_mutating_threshold --deselect tests/test_injection_benchmark.py::test_json_determinism_and_cli_no_write_without_out --ignore=tests/test_injection_ci_gate.py --ignore=tests/test_export_ui.py --ignore=tests/test_injection_benchmark_export.py --ignore=tests/test_knowledge_coverage.py --ignore=tests/test_new_doc.py
     ```
   - For the other 5 packages (`knowledge`, `harness`, `metrics`, `closedloop`, `runtime`):
     ```powershell
     pytest -q
     ```

## Holdout Budget Ownership

- `pipeline.experiment_loop promote` is the **only** caller of `--split holdout` and the **sole owner** of `holdout_queries_used` in `campaign.json`.
- Budget cap: **6** holdout queries per campaign.
- Attempting a 7th holdout query exits with code `3` and prints `HOLDOUT_BUDGET_EXHAUSTED`.
- Before merging into staging, `promote` asserts `git -C <staging-wt> rev-parse --abbrev-ref HEAD == exp/staging` and merges via `git -C <staging-wt> merge --no-ff exp/<id>` (aborting cleanly on merge conflict).
- Holdout gate requires:
  - Every Tier 1 holdout case passes and the split is nonempty
  - Tier 2 and Tier 3 holdout non-decreasing vs. staging baseline
  - Tier 3 overall non-decreasing
  - No Tier 1 dev regression

## Stop Conditions

The campaign stops automatically when any of the following conditions is reached:
1. **`TARGET_MET`:** Combined Tier 2 overall `dev_t2_passed + holdout_t2_passed >= 19` (an absolute target in the [controller](../packages/pipeline/src/pipeline/experiment_loop.py#L18-L23)), computed directly from that single promotion's dev and holdout reports with zero extra holdout queries.
2. **Iteration cap:** `12` total iterations completed.
3. **Stagnation cap:** `4` consecutive non-promotions.
4. **Holdout budget cap:** `6/6` holdout queries used.
5. **Hypothesis exhaustion:** No untried hypotheses remain.

## `--publish` PR Workflow

- GitHub CLI (`gh`) is **never** invoked unless `--publish` is explicitly passed to `experiment_loop.py promote`.
- On the first promotion with `--publish`, `experiment_loop.py` opens a cumulative draft PR:
  ```powershell
  gh pr create --draft --base main --head exp/staging --title "..." --body "..."
  ```
- After each subsequent promotion, it updates the PR body with the latest cumulative metrics and promoted hypotheses.
- When any stop condition is reached, it marks the PR ready for review via `gh pr ready`.
