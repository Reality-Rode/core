## Summary

Reject a workflow change on an existing Studio assignment and provide a separate Codex command to start a local workflow at step zero with the existing feature.

Refs #280. Draft pending independent review and required checks.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1242-L5229`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/src/pipeline/session_hook.py#L1242-L5229) Check Studio workflow identity and validate a new local admission against its source assignment.
- [`packages/pipeline/src/pipeline/claude_hook.py:L558-L2320`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/src/pipeline/claude_hook.py#L558-L2320) Expose the Codex workflow start command and check the transition before recording the previous task.
- [`packages/pipeline/tests/test_codex_local_workflow.py:L1-L141`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/tests/test_codex_local_workflow.py#L1-L141) Exercise same-role changes, check-only calls, fresh assignment scope and Codex context delivery.
- [`docs/local-workflows.md:L1-L9`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/docs/local-workflows.md#L1-L9) Explain how to preflight a fresh session and keep its feature.
- [`docs/roadmap.md:L3-L61`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/docs/roadmap.md#L3-L61) Put Codex interruptions and provider parity ahead of comparative studies and retain the isolation gates.

## Why

The harness acknowledged a switch even when the saved Studio ticket and the next Codex turn stayed on the previous workflow. A new role alone could start another default ticket.

## Subsystem Impact

The session hook validates the source team and new assignment. Codex records prior activity separately and obtains fresh instructions on the next turn. Managed workflows retain their operator path.

## Verification

- From the checkout root with the six package source directories on `PYTHONPATH`, `python -B -m pytest -q packages/pipeline/tests/test_codex_local_workflow.py packages/pipeline/tests/test_codex_hook.py::test_a_reviewer_can_check_and_complete_but_not_change_its_role packages/pipeline/tests/test_codex_hook.py::test_the_user_can_allow_one_command_for_one_task` passed all 5 tests on Python 3.13.11.
- The broader hook and team run initially exposed a reviewer instruction regression. Limiting the new note to team and Studio conversations fixed it. The affected test passed in the focused rerun. Full regression checks remain pending.
- The disposable fixtures checked the original ticket and files before and after preflight, rejected an unavailable workflow and an occupied session ID, and verified feature identity and permission scope on the next Codex turn and resume.
- `git diff origin/main...origin/feat/team-repository-routing -- packages/pipeline/src/pipeline/session_hook.py packages/pipeline/src/pipeline/claude_hook.py | git apply --check` passed against the candidate. Combined behavior still needs a separate run with #279.
- `git diff --check` passed.
