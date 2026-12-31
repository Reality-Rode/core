# Claiming a Core issue across chats

Use the [roadmap](roadmap.md#next-assignments) for priority, the [issue](https://github.com/Reality-Rode/core/issues) for ownership and the PR for evidence. This is a proposed contributor convention. GitHub does not enforce these claims. A coordinator can run it manually. Only post or assign work with permission.

## Pick one assignment

1. Read the current roadmap on `main`. Search open and closed issues, active PRs and merged changes for the same outcome. Join an existing effort through its owner. If a roadmap row has no issue, ask the coordinator to open one before implementation. Reuse its title, milestone, prerequisites and completion check. Include the allowed files and the command or observation that will prove completion.
2. Check for overlapping paths on other active issues, including work in different teams. Reserve product files exclusively. Treat the roadmap and changelist as shared integration files under the rules below.
3. Claim the issue with a unique **public** branch name. An assignee alone cannot distinguish two chats using one account. Use a new branch and dedicated worktree from the latest `origin/main` for independent work. Resume the existing branch and worktree after an explicit handoff. Keep local paths, session IDs, logs, model prompts and customer data out of GitHub.

## Make the claim visible

Use a fresh issue comment for each transition. Keep prior comments intact. This illustrative claim reserves a proposed file in a synthetic example.

```text
CLAIM docs/example-check-a7
Milestone 1 · distinguish missing outcomes
Owns docs/example-check.md
Verify the example covers success, failure and unknown
Next update 2027-01-04 16:00 UTC
```

Re-read the issue in GitHub timeline order before editing. The earliest outstanding claim by an authorized contributor wins. The coordinator confirms the winning branch and file scope on the issue before the writer starts. If a chat cannot post, it sends its claim to the coordinator and waits for confirmation. If two chats claim at once, the later one posts `WITHDRAW <its branch>` and stops. A withdrawal releases only that claim. If order, authority or overlapping file ownership is unclear, wait for the coordinator. A claim cannot override an existing PR or another worker’s checkout.

| Event | What the owner or coordinator records |
| --- | --- |
| Blocked | `BLOCKED <branch>` with the missing decision, dependency and next check. Ownership remains in place. |
| Review | `REVIEW <branch>` with the PR link, verification result and remaining uncertainty. Keep the claim through review and rework. |
| Handoff | The owner posts `HANDOFF <branch>` with the agreed successor reference, last commit, outstanding checks and any uncommitted work. The successor acknowledges before writing and continues on the same branch under the original claim. The original writer stops first. |
| Stale or abandoned | A missed update prompts a coordinator check. Inspect the PR and branch, contact the owner and account for unpublished work. Only the owner or coordinator can post `RELEASE <branch>` with a reason before a fresh claim. Silence alone never transfers ownership. |
| Merged | Verify the merge commit is on `origin/main`, the roadmap reflects the result and the issue closed if complete. Link any remaining issue and release the claim. A closed, unmerged PR leaves the work open. |

## Update the roadmap in the delivery PR

- Link the issue. Use `Closes #N` only for the PR that satisfies the full issue. For partial work, use `Refs #N` and name what remains. Include checks and results in the PR description and [changelist](../CHANGELIST.md).
- Edit just the relevant [milestone row](roadmap.md#order-of-operations) and affected queue entry in the same PR. Name the capability, link the issue or PR, and leave the next observable check. For a fix that leaves the milestone unchanged, add the regression evidence to that row. Keep the roadmap focused on outcomes. Record progress and blockers on the issue.
- Before merge, compare with the latest `origin/main`. If two PRs change the same row, the coordinator orders them. The second owner incorporates the first result and reapplies only the remaining change. Keep the changelist specific to the current PR. Check links, re-run affected checks and review the new head.
- An implementation PR can close a tooling issue while a pilot stays open. For example, a report that counts returns leaves the [20-request reconciliation](metrics.md#first-20-code-review-requests) outstanding. Publish only approved aggregate results following the [publication guidance](publication-safety.md).

## Check the other providers

When a pull request fixes a fault or adds a feature for one provider or application, check the same thing in the others. Update the matching row in [provider parity](provider-parity.md) in that pull request. For each other provider, fix the gap, link an issue or give the reason it stays. Write "not tested" when you could not run it.

## Try it with two chats

Give both chats the same synthetic issue. One claims it, the other re-reads the timeline and withdraws. Give the second chat a different issue sharing one product file. It should wait or negotiate a narrower scope. Then hand off the original work and verify exactly one writer resumes. Finally close the test PR without merging and check that the roadmap still shows the work as unfinished.

## Replay a snapshot

From the repository root, save the following synthetic example as `timeline.json` outside the checkout. In PowerShell, run `Get-Content -Raw <path-to-timeline.json> | python -B scripts/issue_ownership.py` with the actual file path. On a POSIX shell use `python -B scripts/issue_ownership.py < /path/to/timeline.json`.

```json
{
  "complete": true, "coordinator": "lead", "writers": ["left", "right"],
  "main_commits": [],
  "issues": [
    {"id": 1, "priority": "P1", "paths": ["src/", "docs/roadmap.md"]},
    {"id": 2, "priority": "P0", "paths": ["src/widget.py"]},
    {"id": 3, "priority": "P2", "paths": ["guide.md"]}
  ],
  "events": [
    {"id": 1, "issue": 1, "action": "CLAIM", "actor": "left", "branch": "feat/a"},
    {"id": 2, "issue": 1, "action": "CLAIM", "actor": "right", "branch": "feat/b"},
    {"id": 3, "issue": 1, "action": "CONFIRM", "actor": "lead", "branch": "feat/a"}
  ]
}
```

Read `audit` in event order. The first claim reserves the files, the second loses and only confirmation lets `left` write. Check `issues["1"].writer` before proceeding. A null writer means wait. Issue 2 waits for the overlapping directory, so `next` recommends 3. The script only reads JSON from standard input and prints a report. It cannot fetch, authenticate, post, edit, assign or start work. Refresh the timeline before acting on a result.

### Prepare the input

A trusted coordinator checks the account, authority, branch, scope and order against the source timeline. Assign distinct public writer references even when chats share a login. Keep the coordinator reference separate. Never treat a comment's own claim of authority as evidence. Include all active issues and PRs in scope, with their original claims and later events. Resolve ambiguous order, unverifiable authority or an existing checkout without a matching claim before marking the snapshot complete.

- Give each event a stable positive integer `id` in global timeline order across issues. Preserve it on retries. Identical redeliveries count once. Conflicting copies, unknown issue IDs, invalid JSON, `complete: false` or a nonempty `errors` list yield exit 2 and no recommendation. On a failed API read or missing page, mark the input incomplete and retry from a consistent snapshot. Exit 0 means the report is ready. Inspect rejected events even on success.
- Give each issue a positive integer ID and its approved, fixed repository-relative paths. Use forward slashes and literal names, including any shared files. The check compares paths case-insensitively and includes descendants. Only exact shared entries for `docs/roadmap.md` and `CHANGELIST.md` may coincide. For each `reconcile_with` pair, agree on merge order, compare the affected rows and refresh the second PR's changelist. Coordinate scope changes separately.
- Set `priority` to P0, P1, P2 and so on. The smallest number wins, then the lowest issue ID. Optional `needs` lists prerequisite issue IDs that must reach `done`. Use `"blocked": true` for issues unavailable from the outset. For interruptions after claiming use a timeline event.

### Record transitions

Keep the five event fields in the example. Each new claim uses a fresh branch. A pending owner can `WITHDRAW`. A losing withdrawal cannot remove another reservation. Only the coordinator can `CONFIRM`. An owner or coordinator can mark `BLOCKED` or `STALE` after checking the update deadline. Use `RESUME` on the same branch to clear a pause or return from review for rework. To transfer, the owner sends `HANDOFF` with `"to": "right"`, then that successor sends `ACK` on the original branch. Neither writes while awaiting acknowledgement. A paused assignment stays paused after transfer.

During a transfer, `resume_state` tracks interruptions and review updates. A block or PR recorded before acknowledgement still applies afterward.

For `REVIEW`, supply the PR's actual head branch, linked issue numbers, verification result, changed files and state (`open`, `closed` for unmerged, or `merged`). Append another review event as evidence changes. For example, append these events to the first timeline.

```json
[
  {"id": 4, "issue": 1, "action": "REVIEW", "actor": "left", "branch": "feat/a",
   "pr": {"branch": "feat/a", "links": [1], "verification": "unit tests passed",
          "files": ["src/widget.py", "docs/roadmap.md"], "state": "merged", "commit": "abc"}},
  {"id": 5, "issue": 1, "action": "RELEASE", "actor": "lead", "branch": "feat/a",
   "disposition": "complete", "reason": "Delivery and merge checked"}
]
```

With an empty `main_commits`, `missing` includes `merge-on-main` and the claim remains in review. Add the synthetic commit `"abc"` to that array and replay to see issue 1 finish and issue 2 become the recommendation. For real evidence use full merge commit IDs only after fetching main and checking `git merge-base --is-ancestor <merge-sha> origin/main` exits 0. Check the quality of the verification and the actual roadmap change manually. The report checks their presence.

Only the owner or coordinator can release with a reason. A complete release needs the matching merged delivery, issue link, verification, roadmap file and confirmed commit. A closed unmerged PR keeps the issue unfinished. After recovering unpublished work, use `"disposition": "abandon"` to free unfinished work for a fresh claim. An open or merged PR prevents abandonment.

Run `python -B -m unittest discover -s scripts -p 'test_issue_ownership.py'` to replay the synthetic checks.
