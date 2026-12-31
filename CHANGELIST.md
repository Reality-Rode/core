## Summary

Set the version of RealityRode, its packages and its two plugins to 0.2.0 for the next release.

## Changes

- The workspace, the six packages, the Claude Code plugin and the Codex plugin say 0.2.0.
- [`docs/codex.md:L11`](https://github.com/Reality-Rode/core/blob/chore/version-0.2.0/docs/codex.md#L11) says that Codex needs 0.2.0 or later, and no longer tells people to stay on `main`.
- [`packages/pipeline/tests/claude_code/test_claude_plugin_cli.py:L98`](https://github.com/Reality-Rode/core/blob/chore/version-0.2.0/packages/pipeline/tests/claude_code/test_claude_plugin_cli.py#L98) updates the plugin from 0.2.0 to 0.3.0, so that it still tests a real update.

## Why

The release tag, the packages and the plugins should name the same version. Release 0.1.0 had no Codex plugin, so its guide sent people to `main`.

## Subsystem Impact

Version numbers and one line of the Codex guide. No behavior changes.

## Verification

- `test_claude_plugin.py` passed on Linux with Python 3.13.
- The changed update test needs the Claude Code program and was not run locally. GitHub's checks run it, and the Codex plugin tests.
