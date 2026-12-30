## Summary

Work package CC-02 of the Claude Code compatibility plan. Offline tests now run the real Claude Code CLI and check what reached the model, which hooks fired and which files were written.

## Changes

- `packages/pipeline/tests/claude_code/claude_rig.py` imitates the Messages API on localhost and runs the CLI with a dummy key, a temporary home folder and an allowlisted environment. Other hosts are refused and recorded.
- `packages/pipeline/tests/claude_code/test_claude_cli.py` reproduces findings F2, F3 and F4 and checks the saved hook inputs against the CLI.
- `packages/pipeline/tests/claude_code/hook_inputs/` holds sanitized hook inputs for unit tests that don't need the CLI.
- `packages/pipeline/tests/claude_code/cli-version.txt` is the only place the CLI version is pinned.
- `.github/workflows/ci.yml` runs the pinned version on Linux and Windows, and the latest version without blocking.

## Verification

- On Windows with the pinned CLI, `python -B -m pytest -q tests/claude_code` passed in `packages/pipeline`. Linux runs in CI.
- Scripted replies cannot show how a real model would answer.
