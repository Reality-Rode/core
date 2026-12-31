## Summary

In a Studio organization, a request to make something can now start as the specialist that the workflow offers for it, such as a 3D artist. Before, a specialist was chosen only if the request contained its role ID, so art requests started as the gameplay engineer, and the organization's "Choosing a role" checks for art failed.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1413-L1423`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/src/pipeline/session_hook.py#L1413-L1423) chooses a specialist from the workflow's `ticket_roles` if it fits clearly better than every step and one of its `routing_keywords` matches. Work for several specialists starts with the first step, the producer.
- [`packages/pipeline/src/pipeline/session_hook.py:L1430`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/src/pipeline/session_hook.py#L1430) accepts only requests to make something. Programming, questions, plans, tests, reviews, security work and requests that rule out edits keep a workflow role.
- [`packages/pipeline/src/pipeline/session_hook.py:L2020`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/src/pipeline/session_hook.py#L2020) keeps the earlier choice for a session that can't become the ticket: without `--auto-role`, with paths outside the specialist's folders, or already in progress.
- `routing_exclusions` in a role now works: those phrases never choose a role from outside the workflow's steps.
- [`packages/pipeline/src/pipeline/export_ui.py:L78`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/src/pipeline/export_ui.py#L78) finds the team of the organization's project, so that [`packages/pipeline/src/pipeline/injection_benchmark.py:L407`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/src/pipeline/injection_benchmark.py#L407) checks the roles that real sessions get.
- [`packages/pipeline/tests/test_role_outside_workflow.py:L1`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/packages/pipeline/tests/test_role_outside_workflow.py#L1) covers these cases, and [`docs/ui-spec.md:L188`](https://github.com/Reality-Rode/core/blob/fix/specialist-role-choice/docs/ui-spec.md#L188) describes the rule.

## Why

A workflow can list specialists, but nothing chose them. The pull request before this one ([#173](https://github.com/Reality-Rode/core/pull/173)) only named them in a note.

## Subsystem Impact

Role choice in Studio organizations with a directory team, for every provider. Other organizations are unchanged. No session gains rights that naming the role did not already give: without assigned paths the ticket is read-only, and with them the specialist's folders still apply.

- A request that uses a specialist's keyword for something else, such as "Build the terrain rules", can start as the specialist. `routing_exclusions` can prevent that.
- If only a subfolder of the project is assigned to a team, the checks still run without a team.

## Verification

On Linux with Python 3.13:

- `pytest` in `packages/pipeline`: 3,880 passed, 38 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change.
- `python -m pipeline.ci_gate`: passed.
- With one organization's own roles and checks, 24 of 29 passed before the change and all 29 pass now.
- An independent review found questions and code requests that became tickets, a changed role for sessions with other paths, a slower export and a slow pattern on long text. These are fixed and tested.
