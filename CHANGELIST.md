## Summary

Show that refused approvals have no effect in the playtest and art review queues, and document how each queue returns to manual review. Refs [#107](https://github.com/Reality-Rode/core/issues/107).

## Changes

- [`packages/pipeline/tests/test_workflow_approvals.py:L321-L332`](https://github.com/Reality-Rode/core/blob/feat/approval-safety-107/packages/pipeline/tests/test_workflow_approvals.py#L321-L332) stands in for a review tool and performs one effect for each new inbox item in either queue.
- [`packages/pipeline/tests/test_workflow_approvals.py:L347-L384`](https://github.com/Reality-Rode/core/blob/feat/approval-safety-107/packages/pipeline/tests/test_workflow_approvals.py#L347-L384) covers unapproved, denied, revoked, revised, expired, paused, restored and mode-changed requests, and one sent to the other queue.
- [`packages/pipeline/tests/test_workflow_approvals.py:L388-L410`](https://github.com/Reality-Rode/core/blob/feat/approval-safety-107/packages/pipeline/tests/test_workflow_approvals.py#L388-L410) stops a delivery before and after the save. A retry gives one effect and spends one delivery.
- [`packages/pipeline/tests/test_workflow_approvals.py:L413-L448`](https://github.com/Reality-Rode/core/blob/feat/approval-safety-107/packages/pipeline/tests/test_workflow_approvals.py#L413-L448) spends one queue's limit, returns it to assisted approval and delivers from the other queue.
- [`docs/plans/action-approvals.md`](https://github.com/Reality-Rode/core/blob/feat/approval-safety-107/docs/plans/action-approvals.md#when-manual-review-resumes) lists what stops a queue and how the owner continues.

## Why

Existing tests checked most refusals one at a time, some only in memory. Nothing counted effects across both queues, tested an interrupted save, or told the owner when manual review resumes.

## Subsystem Impact

Tests and documentation only. The approval code already behaved as the issue asks, so it is unchanged. External actions stay off.

## Verification

On Linux with Python 3.12, with disposable credentials and synthetic runs:

- The 12 new test cases pass, along with 37 existing approval tests.
- A code review found one documentation error. Recovering from a changed policy needs a new managed run, and the guide now says so.

## Remaining work

Unattended use still depends on [#98](https://github.com/Reality-Rode/core/issues/98), which has draft PR [#165](https://github.com/Reality-Rode/core/pull/165), and on [#106](https://github.com/Reality-Rode/core/issues/106). Issue #107 stays open until those are settled.
