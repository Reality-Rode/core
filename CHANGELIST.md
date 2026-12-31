## Summary

Show that a delivery repeated after an interruption has one effect, and say plainly when a receiver cannot confirm what happened. Closes [#98](https://github.com/Reality-Rode/core/issues/98). External publication stays disabled.

## Changes

- [`packages/pipeline/src/pipeline/workflow_recovery.py:L31-L61`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/workflow_recovery.py#L31-L61) gives each delivery an identity: the operation ID that already survives restarts and retries, plus a digest of the work it carries.
- [`packages/pipeline/src/pipeline/workflow_recovery.py:L64-L85`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/workflow_recovery.py#L64-L85) compares a receiver's saved receipt with that identity. The result is delivered, not delivered, conflict or unknown. It reads only, and an error or incomplete answer is unknown.
- [`packages/pipeline/src/pipeline/workflow_recovery.py:L131`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/workflow_recovery.py#L131) adds the digest and `delivery_status: unknown` to the recovery report for a delivery that was sent but never confirmed.
- [`packages/pipeline/src/pipeline/workflow_recovery_checks.py:L156-L202`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/workflow_recovery_checks.py#L156-L202) is a local receiver that saves its effect and receipt together. It keeps effects without a unique key, so a repeated effect would show.
- [`packages/pipeline/src/pipeline/workflow_recovery_checks.py:L405-L500`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/workflow_recovery_checks.py#L405-L500) adds four checks: a stop before saving, a stop after saving, changed work under a used operation ID, and a receiver that cannot answer.
- [`packages/pipeline/src/pipeline/dashboard_records.py:L88`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/src/pipeline/dashboard_records.py#L88) names the four new checks in the dashboard.
- [`packages/pipeline/tests/test_workflow_recovery.py:L243-L312`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/packages/pipeline/tests/test_workflow_recovery.py#L243-L312) kills the sending process at both points, and sends one delivery from four processes at once.
- [`docs/managed-run-recovery.md`](https://github.com/Reality-Rode/core/blob/fix/delivery-once-98/docs/managed-run-recovery.md#check-a-delivery-after-an-interruption) tells the operator what to record for each status.

## Why

The harness already refused to repeat an unconfirmed delivery, but nothing showed that a receiver would apply a repeat once, or refuse different work under the same ID. That had to be shown before external publication.

## Subsystem Impact

Recovery reports gain two fields on unconfirmed deliveries. Nothing is sent, retried or reconciled automatically, and no saved format changes. The workflow controller is unchanged.

## Verification

On Linux with Python 3.12, with synthetic records only:

- Full pipeline test suite: 2,999 passed, 12 skipped.
- The eight recovery checks passed.
- A separate code review found three problems: a lookup that could miss a delivery in progress, and two places where the guide claimed more than the digest covers. All three are fixed.

## Remaining work

Only a synthetic receiver was checked. Before connecting a real one, pass the payload digest to its handler and run the same checks against it.
