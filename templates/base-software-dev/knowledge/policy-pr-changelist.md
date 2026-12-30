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

## Draft Until Ready

- Open every pull request as a draft (`gh pr create --draft`). An open pull request that is not a draft counts as ready to merge, and a person or an automated process may merge it at any time.
- Mark it ready (`gh pr ready <number>`) only when its reviews and required checks are finished and it is safe to merge on its own.
- Keep it a draft while it depends on another unmerged pull request or a pending decision. Say in the pull request what it is waiting for.
- If a problem appears after it is marked ready, return it to draft (`gh pr ready <number> --undo`) before doing anything else.
- The completion hook opens new pull requests as ready. Open the draft before completing the workflow. The hook then only updates the description and leaves the draft state alone.
- If the repository does not support draft pull requests, push the branch and open the pull request only when it is ready.
