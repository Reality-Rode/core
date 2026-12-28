---
id: policy-pr-changelist
type: policy
source: internal
owner: system
confidence: 0.95
effective_from: 2026-12-25
effective_to: null
supersedes: null
tags:
- delivery
- changelist
---

Every feature-delivery pull request must maintain a committed `CHANGELIST.md` at the repository root that is also used as the pull request description (`gh pr create --body-file CHANGELIST.md` / `gh pr edit --body-file CHANGELIST.md`).

## Required Sections

`CHANGELIST.md` and PR bodies must include all five of the following non-empty sections:

1. `## Summary` — concise overview of what the change delivers.
2. `## Changes` — file-by-file list of changes. Every entry MUST use a **clickable GitHub blob file-and-line link**:
   - Range: `[`path/to/file.py:Lstart-Lend`](https://github.com/<owner>/<repo>/blob/<branch-or-sha>/path/to/file.py#Lstart-Lend)`
   - Single line: `[`path/to/file.py:L<line>`](https://github.com/<owner>/<repo>/blob/<branch-or-sha>/path/to/file.py#L<line>)`
   - Follow each link with what changed and why.
   - Full GitHub blob URLs are required so links are clickable both when viewing `CHANGELIST.md` on GitHub and when `CHANGELIST.md` is used verbatim as the PR description (`--body-file CHANGELIST.md`). Bare `path:L1-L2` references without a clickable GitHub blob URL are not allowed.
3. `## Why` — motivation, problem solved, and design rationale.
4. `## Subsystem Impact` — names the harness subsystem(s) touched and the functionality improved.
5. `## Verification` — exact verification commands run and their observed results.

## Commit & Hook Hygiene

- `CHANGELIST.md` must be tracked by git and have no uncommitted changes before the completion hook opens or updates a PR.
- The completion hook never pushes branches or merges PRs; push the feature branch explicitly before running live PR creation/update.
