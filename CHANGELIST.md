## Summary

The dashboard's Update button and the install guides follow published releases instead of `main`.

## Changes

- [`dashboard/server/dashboardUpdate.ts:L18-L81`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/dashboard/server/dashboardUpdate.ts#L18-L81) finds the highest `vX.Y.Z` tag on the official remote. A release checkout moves to it. A clean `main` fast-forwards to it, and a `main` already ahead waits for the next release. Previews, feature branches and other detached commits are left alone.
- [`dashboard/src/components/shell.tsx:L93-L95`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/dashboard/src/components/shell.tsx#L93-L95) says the update installs the latest release.
- [`dashboard/scripts/dashboard-update.test.mjs:L29-L107`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/dashboard/scripts/dashboard-update.test.mjs#L29-L107) covers both kinds of checkout, unreleased and preview versions, local edits, ignored files and offline use.
- [`dashboard/README.md:L17-L25`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/dashboard/README.md#L17-L25) describes the new button.
- [`README.md:L28-L54`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/README.md#L28-L54) and [`docs/claude-code.md:L14-L38`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/docs/claude-code.md#L14-L38) check out the latest release after cloning.
- [`docs/claude-code.md:L81-L105`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/docs/claude-code.md#L81-L105) updates to the latest release, and tells people whose `main` is newer to wait.
- [`docs/codex.md:L11-L12`](https://github.com/Reality-Rode/core/blob/claude/project-thread-kfxi53/docs/codex.md#L11-L12) keeps Codex users on `main` for now, because release 0.1.0 has no Codex plugin.

## Why

The website now installs the latest release. The button only worked on `main`, so those installs never saw an update, and the guides still put new people on unreleased work.

The button now appears for every newer release, not only when dashboard files differ, because the other packages matter to a release install too. It reads tags with Git rather than calling the GitHub API, so a `vX.Y.Z` tag counts as a release as soon as it is pushed.

Release 0.1.0 contains the old button. Those installs must update by hand once.

## Subsystem Impact

Dashboard updates and installation guides. No change to the harness, policies or records.

## Verification

- `npm test` in `dashboard`: 348 passed.
- `npm run build` in `dashboard`: passed.
- The new check against the real GitHub remote offers nothing to a `v0.1.0` checkout, which is the latest release.
- The bash checkout command selected `v0.1.0` in a fresh clone. The PowerShell version was not run.
