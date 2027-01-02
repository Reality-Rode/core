## Summary

Reject a workflow change on an existing Studio assignment and provide a separate Codex command to start a local workflow at step zero with the existing feature.

Refs #280. Draft pending independent review and required checks.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py:L1258-L5267`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/src/pipeline/session_hook.py#L1258-L5267) Check Studio workflow identity and validate a new local admission against its source assignment.
- [`packages/pipeline/src/pipeline/claude_hook.py:L35-L2391`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/src/pipeline/claude_hook.py#L35-L2391) Add explicit Codex workflow starts, verify scope and recover interrupted draft saves.
- [`packages/pipeline/tests/test_codex_local_workflow.py:L1-L256`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/tests/test_codex_local_workflow.py#L1-L256) Exercise same-role changes, check-only calls, fresh assignment scope and Codex context delivery.
- [`docs/local-workflows.md:L1-L11`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/docs/local-workflows.md#L1-L11) Explain how to preflight a fresh session and keep its feature.
- [`docs/roadmap.md:L3-L61`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/docs/roadmap.md#L3-L61) Put Codex interruptions and provider parity ahead of comparative studies and retain the isolation gates.
- [`packages/pipeline/src/pipeline/codex_hook.py:L72`](https://github.com/Reality-Rode/core/blob/fix/codex-local-workflow-routing/packages/pipeline/src/pipeline/codex_hook.py#L72) Bind approval to the effective assignment when checking workflow-start.

## Why

The harness acknowledged a switch even when the saved Studio ticket and the next Codex turn stayed on the previous workflow. A new role alone could start another default ticket.

## Subsystem Impact

The session hook validates the source team and new assignment. Codex records prior activity separately and obtains fresh instructions on the next turn. Managed workflows retain their operator path.

## Verification

- From the checkout root with the six package source directories on `PYTHONPATH`, `python -B -m pytest -q packages/pipeline/tests/test_codex_local_workflow.py packages/pipeline/tests/test_codex_hook.py::test_a_reviewer_can_check_and_complete_but_not_change_its_role packages/pipeline/tests/test_codex_hook.py::test_the_user_can_allow_one_command_for_one_task` passed all 7 tests on Python 3.13.11.
- The earlier seven-module test run exposed one default reviewer session-note regression among 619 tests. Restricting new instructions to relevant chats fixed that case on rerun. GitHub Actions covers the full suite.
- The disposable fixtures checked the original ticket and files before and after preflight, rejected an unavailable workflow and an occupied session ID, and verified feature identity and permission scope on the next Codex turn and resume.
- The initial #279 integration passed 15 regression checks and four host controls. The revised fixture checks neutral guidance on Codex, Claude Code, OpenCode and Grok Build, interrupted draft recovery, changed feature and policy scope, and reserved-ID protection. A late admission refusal can still record prior work under its original assignment.
- The 7 focused checks passed again after adding a recovery prompt, an intervening read and a blocked write to the interrupted-save case. With #279, the prior routing revision passed 17 repository and session tests plus 12 adapter cases in isolation.
- After CI caught a missing switch lock, the original switch locking was restored. The 7 focused checks above plus `packages/pipeline/tests/test_features.py::test_feature_preview_leaves_session_unchanged_and_switch_still_locks` passed together, 8 of 8.
- `git diff --check` passed.
