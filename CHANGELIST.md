## Summary

Make the collaborative studio example's message permissions and review gates work in practice, checked offline from start to finish. Refs [#102](https://github.com/Reality-Rode/core/issues/102). The example stays preview only.

## Changes

- [`packages/pipeline/src/pipeline/workflow_engine.py:L532-L550`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/src/pipeline/workflow_engine.py#L532-L550) treats a step that requires a trusted check as a review gate in any managed workflow. Before this, only Feature Delivery had gates, so the example could never pass its replay, code review or security review.
- [`packages/pipeline/src/pipeline/workflow_engine.py:L553-L571`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/src/pipeline/workflow_engine.py#L553-L571) refuses a gate with nothing to review, two independent checks or a patch as its output, before a run starts.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L435-L486`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/src/pipeline/workflow_controller.py#L435-L486) binds a gate's evidence to all the accepted work it covers. Feature Delivery bindings are unchanged, so evidence for active runs stays valid.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L488-L499`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/src/pipeline/workflow_controller.py#L488-L499) gives the operator the exact text to review when the work is not a patch.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L306-L310`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/src/pipeline/workflow_controller.py#L306-L310) stops messages when the run's team no longer has the workflow. Work already assigned can still finish.
- [`packages/pipeline/tests/test_workflow_collaboration.py:L1-L340`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/packages/pipeline/tests/test_workflow_collaboration.py#L1-L340) runs an installed copy of the example with synthetic work.
- [`docs/plans/workflow-checks.md`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/docs/plans/workflow-checks.md#review-gates-in-other-workflows), [`docs/ui-spec.md`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/docs/ui-spec.md) and [`docs/roadmap.md`](https://github.com/Reality-Rode/core/blob/feat/studio-review-gates-102/docs/roadmap.md) describe the gates and what is still missing.

## Why

The example declared who may message whom and which reviews are required, but the controller could not finish it. Its permissions and gates had to be shown working before it can leave preview.

## Subsystem Impact

A custom managed workflow that requires a trusted check now needs a typed verdict and matching evidence at that step, and failed evidence to reject. Such a step could not be accepted at all before. No saved format changes.

## Verification

On Linux with Python 3.12, with synthetic work only:

- The nine new tests pass. They cover an allowed exchange, a rejection with rework, and exported counts by direction without message text or identifiers.
- They also refuse an undeclared reverse message, a wrong message type, a stale attempt, another team, a revoked run, size, time and round limits, a message used as approval, evidence from another gate and evidence from before rework.
- 183 existing workflow, team and evidence tests pass, including Feature Delivery without messages.
- A separate code review found no bugs that needed a change.

## Remaining work

Only offline peers can be assigned to answer messages. Issue #102 stays open for live peers and one supervised live run, which needs a provider account and may cost money. Remove `preview_only` after that.
