## Summary

When an active role outside the selected workflow fits a task clearly better, the admission reply now names it and says which ticket or workflow offers it. The chosen role and all permissions stay the same. Fixes [#146](https://github.com/Reality-Rode/core/issues/146).

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1249-L1291`](https://github.com/Reality-Rode/core/blob/fix/better-role-hint/packages/pipeline/src/pipeline/session_hook.py#L1249-L1291) matches the task a second time against every role that the organization and team may use, for Studio organizations and directory teams only. It adds `outside_role` when such a role scores at least 1.5 higher than every step of the workflow.
- [`packages/pipeline/src/pipeline/session_hook.py:L1678`](https://github.com/Reality-Rode/core/blob/fix/better-role-hint/packages/pipeline/src/pipeline/session_hook.py#L1678) writes the note, with the options that start the role, or advice to ask the owner.
- [`packages/pipeline/src/pipeline/claude_hook.py:L309`](https://github.com/Reality-Rode/core/blob/fix/better-role-hint/packages/pipeline/src/pipeline/claude_hook.py#L309) tells the user in Claude Code, which can't select another workflow itself.
- [`packages/pipeline/tests/test_role_outside_workflow.py:L1`](https://github.com/Reality-Rode/core/blob/fix/better-role-hint/packages/pipeline/tests/test_role_outside_workflow.py#L1) uses disposable organizations: a matching task, unrelated tasks, and roles that are excluded, inactive or not in the team. It also follows the advice in the note.

## Why

These organizations choose only among the steps of the workflow. A better role was left out without a sign that it exists.

## Subsystem Impact

Role suggestion for Studio organizations and directory teams, for every provider. Matching runs twice there, which adds about 0.02 seconds for a short task.

This is stacked on [#170](https://github.com/Reality-Rode/core/pull/170) and stays a draft until that is merged.

## Verification

On Linux with Python 3.13:

- `pytest -n4` in `packages/pipeline`: 3,263 passed, 20 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change. After the last change to the wording of the note, the 241 tests in the affected files passed.
- `python -m pipeline.ci_gate`: passed.
- An independent review compared 270 replies with the branch below this one and found no change to any role, confidence, refusal or permission. It found that the first version's advice left out options, which is fixed and tested.
