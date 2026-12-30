## Summary

Study whether Claude Code can run managed workflow steps with the guarantees Codex gives today (CC-13). No product code changes.

## Changes

- [`docs/plans/claude-isolation.md:L1`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/docs/plans/claude-isolation.md#L1) compares the options, marks each guarantee and recommends one.
- [`packages/pipeline/tests/claude_code/isolation/test_print_mode.py:L1`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/packages/pipeline/tests/claude_code/isolation/test_print_mode.py#L1) tests the installed program with planted files, plugins, commands and variables.
- [`packages/pipeline/tests/claude_code/isolation/test_agent_sdk.py:L1`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/packages/pipeline/tests/claude_code/isolation/test_agent_sdk.py#L1) and [`packages/pipeline/tests/claude_code/isolation/test_container.py:L1`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/packages/pipeline/tests/claude_code/isolation/test_container.py#L1) test the Agent SDK and a locked-down container. Both skip unless set up.
- [`packages/pipeline/tests/claude_code/isolation/isolation_kit.py:L1`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/packages/pipeline/tests/claude_code/isolation/isolation_kit.py#L1) holds the strict flags and the check that runs before any text is sent.
- [`packages/pipeline/tests/claude_code/claude_rig.py:L95`](https://github.com/Reality-Rode/core/blob/docs/claude-isolation-cc13/packages/pipeline/tests/claude_code/claude_rig.py#L95) also records text that is sent only to count tokens.

## Why

CC-14 needs an option chosen from evidence. **The owner decides between options A to D in the study.** CC-14 does not start before that.

## Subsystem Impact

Documentation and tests only. The Claude Code jobs in CI also run the new print mode tests.

## Verification

- All 34 isolation tests pass offline on Windows with Claude Code 2.1.358, Agent SDK 0.2.205 and a Linux container.
- No account was used and no request left the computer.
- An independent review found two gaps in the first version. Both are closed and tested: messages from other sessions, and a check that sent the role instructions.
