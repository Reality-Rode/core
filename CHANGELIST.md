## Summary

Stop Studio's Claude Code connection from sending the content of a file that is only named in the text.

## Changes

- [`packages/pipeline/src/pipeline/studio_providers/claude_cli.py:L54`](https://github.com/Reality-Rode/core/blob/fix/studio-file-mentions/packages/pipeline/src/pipeline/studio_providers/claude_cli.py#L54) turns off Claude Code's attachment handling for every request.
- [`packages/pipeline/tests/claude_code/test_studio_drafting_cli.py:L64`](https://github.com/Reality-Rode/core/blob/fix/studio-file-mentions/packages/pipeline/tests/claude_code/test_studio_drafting_cli.py#L64) names a file in the text and checks that its content is not in the request.
- [`docs/studio-connections.md:L41`](https://github.com/Reality-Rode/core/blob/fix/studio-file-mentions/docs/studio-connections.md#L41) says how such text is handled.

## Why

Claude Code expands `@path` in a prompt into that file's content before the model runs. Turning tools off does not stop this. Text pasted into Studio could therefore send a readable local file to Claude without the form saying so.

## Subsystem Impact

Studio's **Claude Code (automatic)** connection only.

## Verification

- The new test fails without the change, with the file's content in the request, and passes with it.
- The Studio drafting tests against the real CLI pass offline, and 77 related Studio tests pass.
