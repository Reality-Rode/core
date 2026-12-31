## Summary

In a Studio organization, a request to review something can now start as the specialist reviewer that the workflow offers for it, such as an art reviewer. Before, it started as the code reviewer unless the request named the specialist's role ID. This builds on [#207](https://github.com/Reality-Rode/core/pull/207), which does the same for requests to make something, and must merge after it.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1382`](https://github.com/Reality-Rode/core/blob/feat/specialist-reviewer-choice/packages/pipeline/src/pipeline/session_hook.py#L1382) accepts requests for a review. Reviews of code, changes, tests, plans or security keep a workflow role, and so do requests that also ask for changes or only mention a review.
- [`packages/pipeline/src/pipeline/session_hook.py:L1391`](https://github.com/Reality-Rode/core/blob/feat/specialist-reviewer-choice/packages/pipeline/src/pipeline/session_hook.py#L1391) chooses a reviewer from the workflow's `ticket_roles` if it fits clearly better than every step and one of its `routing_keywords` matches. Its ID must end in `-reviewer`, because only such a role can record a review.
- [`packages/pipeline/tests/test_role_outside_workflow.py:L196`](https://github.com/Reality-Rode/core/blob/feat/specialist-reviewer-choice/packages/pipeline/tests/test_role_outside_workflow.py#L196) adds tests with a made-up reviewer, and [`docs/ui-spec.md:L188`](https://github.com/Reality-Rode/core/blob/feat/specialist-reviewer-choice/docs/ui-spec.md#L188) describes the rule.

## Why

A code reviewer has no criteria for a sculpt or an animation, so a workflow can offer a reviewer who does. Nothing chose that role.

## Subsystem Impact

Role choice in Studio organizations whose `game-delivery` workflow lists a reviewer in `ticket_roles`, for every provider. Everything else starts as before. The ticket is read-only without assigned paths, and with them the role's folders still apply.

A review request that mentions code words, such as "Review the changes to the sculpt", stays with the code reviewer.

## Verification

On Linux with Python 3.13:

- `pytest` in `packages/pipeline`: 3,917 passed, 38 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change. After a last small correction to two patterns, only the 223 tests for roles and sessions ran again, and they passed.
- `python -m pipeline.ci_gate`: passed.
- With one organization's roles and checks, all 29 pass with and without a specialist reviewer added to a scratch copy.
- An independent review found code reviews that reached the specialist, mentions that counted as requests, and a role that could not record its review. These are fixed and tested.
