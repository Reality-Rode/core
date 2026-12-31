## Summary

The OpenCode plugin now stops edits that the session's role does not allow. Closes [#186](https://github.com/Reality-Rode/core/issues/186). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`integrations/opencode/realityrode.js:L128`](https://github.com/Reality-Rode/core/blob/feat/opencode-edit-checks/integrations/opencode/realityrode.js#L128) asks the hook adapter before each call that could change files, and stops the call if the answer is no or if there is no answer.
- [`packages/pipeline/src/pipeline/opencode_hook.py:L90`](https://github.com/Reality-Rode/core/blob/feat/opencode-edit-checks/packages/pipeline/src/pipeline/opencode_hook.py#L90) reads the files that an OpenCode edit or patch names.
- [`packages/pipeline/src/pipeline/codex_hook.py:L34`](https://github.com/Reality-Rode/core/blob/feat/opencode-edit-checks/packages/pipeline/src/pipeline/codex_hook.py#L34) now holds the `allow <code>` reply in a class that both adapters use. Codex behaves as before.
- [`docs/opencode.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-edit-checks/docs/opencode.md#L1) explains the limits and the permission reply. [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-edit-checks/docs/provider-parity.md#L1) is updated.

## Why

A reviewer's edit went through in OpenCode and was only reported when the session was recorded.

## Subsystem Impact

- Reading roles can no longer edit in OpenCode. Other commands need the user's `allow <code>` reply, as in Codex.
- If RealityRode fails, calls that could change files are stopped. Codex lets them run in that case.
- Each edit and shell command waits for one run of the Python program.

## Verification

- OpenCode 1.19.6 with scripted replies: a reviewer's write, edit and shell write were stopped, `git status` and the knowledge search ran, and an allowed command ran after the user's reply.
- Unit tests: patches, assigned paths, permissions and a session that was not admitted.
- Not tested: a real model, an account or a Mac.
