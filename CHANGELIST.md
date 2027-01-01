## Summary

Set the version of RealityRode, its packages and its plugins to 0.3.0 for the next release.

**Merge this last, after the other changes for 0.3.0.** It stays a draft until then.

## Changes

- The workspace, the six packages, and the Claude Code, Codex and Grok Build plugins say 0.3.0.
- [`packages/pipeline/tests/claude_code/test_claude_plugin_cli.py:L98`](https://github.com/Reality-Rode/core/blob/chore/version-0.3.0/packages/pipeline/tests/claude_code/test_claude_plugin_cli.py#L98) updates the plugin to a made-up version, so this test no longer changes with each release.
- [`docs/opencode.md`](https://github.com/Reality-Rode/core/blob/chore/version-0.3.0/docs/opencode.md#update) points to the shared update steps. `git pull` doesn't work on a release checkout.

## Why

The release tag, the packages and the plugins should name the same version.

## Subsystem Impact

Version numbers and one line of the OpenCode guide. No behavior changes.

## Verification

An update from 0.2.1 in a clean copy on Linux, offline, with the real Claude Code 2.1.358 and Codex 0.180.0 and scripted replies:

- The installed Claude Code plugin loaded 0.3.0 in the next session without a plugin command. A reviewer's edit was still refused.
- The Codex plugin kept working with its 0.2.1 copy. After its setup was repeated it said 0.3.0, was skipped until its hooks were trusted, and then worked.
- All earlier sessions were kept, and the dashboard showed them.
- The Update button's code moved a 0.2.1 release checkout and a local `main` at 0.2.1 to 0.3.0.

This will be repeated on the final commit.
