# Changelist

## Summary
Add three roadmap proposals for scoped documentation edits, startup benchmarking and a generalist role for mixed requests.

## Changes
- [`docs/roadmap.md:L41-L53`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/roadmap.md#L41-L53) Queue and index the three proposals in dependency order.
- [`docs/plans/path-aware-edits.md:L1-L30`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/path-aware-edits.md#L1-L30) Define how tool and Git checks should distinguish prose from behavior-changing files.
- [`docs/plans/startup-benchmark-plan.md:L1-L75`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/startup-benchmark-plan.md#L1-L75) Specify a paired startup cost and adherence experiment with a historical baseline.
- [`docs/plans/generalist-role.md:L1-L24`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/docs/plans/generalist-role.md#L1-L24) Define one-off routing, scope limits and rollout criteria.
- [`CHANGELIST.md:L1-L22`](https://github.com/Reality-Rode/core/blob/docs/admission-roadmap/CHANGELIST.md#L1-L22) Record the scope and verification of this documentation PR.

## Why
Saving a requested plan triggered a planner code-edit violation. The proposed boundary lets agents write assigned prose while protecting Markdown that controls agent behavior.

## Subsystem Impact
Documentation only. The proposals cover session admission, Git enforcement, role routing and evaluation. Runtime permissions and workflow behavior remain unchanged.

## Verification
- `git diff --cached --check` passed.
- `git diff --cached --name-only` listed only the five Markdown files above.
- `python -c "from pathlib import Path; from pipeline.pr_changelist_hook import validate_changelist_content as check; assert not check(Path('CHANGELIST.md').read_text(encoding='utf8'))"` passed with the pipeline on PYTHONPATH.
