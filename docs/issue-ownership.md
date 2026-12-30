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

## Try it with two chats

Give both chats the same synthetic issue. One claims it, the other re-reads the timeline and withdraws. Give the second chat a different issue sharing one product file. It should wait or negotiate a narrower scope. Then hand off the original work and verify exactly one writer resumes. Finally close the test PR without merging and check that the roadmap still shows the work as unfinished.
