## Summary

Bring release [0.2.1](https://github.com/Reality-Rode/core/releases/tag/v0.2.1) into `main`. Refs [#222](https://github.com/Reality-Rode/core/issues/222).

**Merge this with a merge commit, not a squash.**

## Changes

- The workspace, the six packages, and the Claude Code and Codex plugins say 0.2.1.
- [`packages/pipeline/tests/claude_code/test_claude_plugin_cli.py:L98`](https://github.com/Reality-Rode/core/blob/fix/release-0.2.1/packages/pipeline/tests/claude_code/test_claude_plugin_cli.py#L98) updates the plugin from 0.2.1 to 0.3.0.
- The release's fix for the **New project with AI** button is already here through [#223](https://github.com/Reality-Rode/core/pull/223).

## Why

0.2.1 was released from its own branch, as 0.2.0 plus one fix. The Update button moves a local `main` only to a release that contains its current commit. A squash would leave the 0.2.1 commit out of `main`, and people who updated to it would not be offered the next release.

## Subsystem Impact

Version numbers only. The Grok Build plugin is new since 0.2.0 and keeps its own version until the next release.

## Verification

- All 14 checks passed on the release commit, `5db3836`.
- The Update button's code moved a fresh copy of 0.2.0 to 0.2.1.
- GitHub's checks run on this branch with `main` merged in.
