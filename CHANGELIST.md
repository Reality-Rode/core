## Summary

Closes #91. Replay a coordinator-prepared timeline to see which branch owns each issue, who can write and which unblocked issue to consider next.

## Changes

- [`scripts/issue_ownership.py:L1-L216`](https://github.com/Reality-Rode/core/blob/feat/issue-ownership-91-g5/scripts/issue_ownership.py#L1-L216) Check ordered events, exclusive paths, handoffs, delivery evidence and queue priority.
- [`scripts/test_issue_ownership.py:L1-L165`](https://github.com/Reality-Rode/core/blob/feat/issue-ownership-91-g5/scripts/test_issue_ownership.py#L1-L165) Replay synthetic races, retries, incomplete reads, pauses, transfers and unmerged closures.
- [`docs/issue-ownership.md:L44-L95`](https://github.com/Reality-Rode/core/blob/feat/issue-ownership-91-g5/docs/issue-ownership.md#L44-L95) Show how to prepare a snapshot and interpret the audit and merge checks.
- [`docs/roadmap.md:L5`](https://github.com/Reality-Rode/core/blob/feat/issue-ownership-91-g5/docs/roadmap.md#L5) Link the check and identify remaining live verification.
- [`CHANGELIST.md:L1-L25`](https://github.com/Reality-Rode/core/blob/feat/issue-ownership-91-g5/CHANGELIST.md#L1-L25) Record the scope and results for this PR.

## Why

Chats can share a GitHub account. A public branch and a confirmed writer distinguish concurrent claims. A missed update or closed PR must leave unfinished work visible.

## Subsystem Impact

Contributor tooling only. The standard-library script reads JSON from stdin. A trusted coordinator still verifies authority, order, scope, verification quality and merge ancestry. There is no GitHub client, workflow deployment or automatic assignment.

## Verification

- `python -B -m unittest discover -s scripts -p 'test_issue_ownership.py'` passed all 11 synthetic checks.
- `python -B -m unittest discover -s scripts` passed all 19 script tests.
- `python -B scripts/issue_ownership.py` with the documented JSON reported issue 3 next, held the merge for confirmation, then recommended issue 2 when the synthetic merge was confirmed.
