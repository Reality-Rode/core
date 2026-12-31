## Summary

One page shows which Claude Code features and fixes also work in Codex, OpenCode and Gemini, and what is missing. Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/docs/provider-parity-162/docs/provider-parity.md#L1) has a table for working sessions and one for Studio. Each cell says works, missing, not possible or not tested, with evidence. Nine gaps are listed as proposed issues.
- [`docs/issue-ownership.md:L36`](https://github.com/Reality-Rode/core/blob/docs/provider-parity-162/docs/issue-ownership.md#L36) asks for this check when a provider fault is fixed.
- [`README.md:L10`](https://github.com/Reality-Rode/core/blob/docs/provider-parity-162/README.md#L10) links to the page.

## Why

Nobody had compared the providers. The shared parts and the Studio fixes work everywhere. Codex and OpenCode have no automatic admission, no edit checks before an edit, no role agents and no setup guide.

## Subsystem Impact

Documentation only.

- The page describes the code with [#167](https://github.com/Reality-Rode/core/pull/167) applied, so merge that first.
- The nine issues are drafted but not opened. #162 stays open until the page links to them.

## Verification

- Codex 0.180.0 and 0.179.0, OpenCode 1.19.6 and Claude Code 2.1.358 ran on Linux with made-up projects and a scripted local model. No account was used.
- For each application, at least one "works" and one "missing" result was seen by running it.
- Claude Code: 99 of its CLI tests passed and 9 were skipped. Two could not run as root and passed as an ordinary user.
- Links to files in the repository were checked.
- Not tested: Windows, macOS, real accounts, and the cells marked "not tested".
