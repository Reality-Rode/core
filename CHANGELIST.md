## Summary

Stop other Claude Code sessions on the same computer from adding text to a Studio draft.

## Changes

- [`packages/pipeline/src/pipeline/studio_providers/claude_cli.py:L43`](https://github.com/Reality-Rode/core/blob/fix/studio-session-messages/packages/pipeline/src/pipeline/studio_providers/claude_cli.py#L43) refuses messages from other sessions for every request.
- [`packages/pipeline/tests/claude_code/test_studio_drafting_cli.py:L77`](https://github.com/Reality-Rode/core/blob/fix/studio-session-messages/packages/pipeline/tests/claude_code/test_studio_drafting_cli.py#L77) sends a message during a draft and checks that it does not reach the request.
- [`docs/studio-connections.md:L41`](https://github.com/Reality-Rode/core/blob/fix/studio-session-messages/docs/studio-connections.md#L41) says so.

## Why

Claude Code sessions of one person can message each other. A message sent while Studio was drafting became part of the prompt, so it could change or spoil the draft. The [isolation study](https://github.com/Reality-Rode/core/pull/151) found this.

## Subsystem Impact

Studio's **Claude Code (automatic)** connection only.

## Verification

- The new test fails without the change because the message is in the request, and passes with it.
- The Studio drafting tests against the real CLI and the related Studio tests pass offline.
