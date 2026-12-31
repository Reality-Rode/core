## Summary

Release 0.2.1: version 0.2.0 plus a readable **New project with AI** button. Refs [#222](https://github.com/Reality-Rode/core/issues/222).

## Changes

- [`dashboard/src/components/TeamExplorer.tsx:L21-L24`](https://github.com/Reality-Rode/core/blob/fix/release-0.2.1/dashboard/src/components/TeamExplorer.tsx#L21-L24) gives the button its own colors, as in [#223](https://github.com/Reality-Rode/core/pull/223).
- The workspace, the six packages and both plugins say 0.2.1.
- [`packages/pipeline/tests/claude_code/test_claude_plugin_cli.py:L98`](https://github.com/Reality-Rode/core/blob/fix/release-0.2.1/packages/pipeline/tests/claude_code/test_claude_plugin_cli.py#L98) updates the plugin from 0.2.1 to 0.3.0.

## Why

The button's label had almost the same color as its background in dark mode, and the same color in light mode. The branch starts at `v0.2.0`, so customers get the fix without the other changes on `main`.

## Subsystem Impact

One dashboard button and version numbers.

**After the release, merge this into `main` with a merge commit, not a squash.** Otherwise the Update button stops working for people whose local `main` moved to 0.2.1, because the next release would not contain that commit.

## Verification

GitHub's checks run on the exact release commit.
