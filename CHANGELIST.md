## Summary

Start with edit attribution and cross-organization isolation, then measure real review outcomes before tuning instructions. The roadmap separates completed implementation from outstanding trials and records Guides, including reference imports and relevant steps for agents, as delivered.

## Changes

- [README.md:L9](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/README.md#L9) Point contributors to the ranked assignments and built-in manager.
- [docs/roadmap.md:L7](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/docs/roadmap.md#L7) Record shipped features through Guides #77 and rank the next decisions while retaining the 14 milestone numbers.
- [docs/issue-ownership.md:L1](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/docs/issue-ownership.md#L1) Define issue claims, overlap checks, handoffs, releases and roadmap updates for concurrent contributors.
- [docs/architecture.md:L18](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/docs/architecture.md#L18) Describe the current Studio pilot, proposal boundary and review evidence.
- [docs/ui-spec.md:L29](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/docs/ui-spec.md#L29) Explain empty teams, Organization Manager, connections and Watchdog controls including bulk dismissal and undo.
- [docs/metrics.md:L42](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/docs/metrics.md#L42) Define the first 20 code-review requests and show how to reconcile returns.
- [CHANGELIST.md:L1](https://github.com/Reality-Rode/core/blob/docs/roadmap-30d/CHANGELIST.md#L1) Summarize the documentation changes and checks for this PR.

## Why

The roadmap still described the visual editor as queued and missed recent Studio and operator features. Multiple chats sharing one account also need a way to tell which contributor owns an issue.

## Subsystem Impact

Core documentation only. The proposed ownership convention uses issue comments, coordinator confirmation and existing PR review. No claim automation, runtime policies, organization data or templates change.

## Verification

- `git diff --cached --check` passed. Checked 125 relative links and anchors, all 14 milestone identifiers and 32 cited merge commits against `gh pr list --state merged --limit 120 --json number,mergeCommit` and `git rev-list origin/main`.
- With workspace package sources and `packages/pipeline/tests` on `PYTHONPATH`, `python -B -m pytest -q --import-mode=importlib packages/pipeline/tests/test_review_metrics.py packages/pipeline/tests/test_review_events.py packages/pipeline/tests/test_outcomes.py packages/harness/tests/test_trial_evidence.py packages/pipeline/tests/test_git_enforcement.py packages/pipeline/tests/test_folder_access.py` passed 94 tests. Two existing datetime deprecation warnings remain.
- Confirmed the worked example against `review_metrics._gate` with and without a cancellation. Walked through simultaneous claims, overlapping files, handoff and closure without merge using synthetic examples. No live issues were modified.
