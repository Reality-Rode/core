## Summary

New users get one guide for RealityRode with Claude Code, from install to removal. The Claude Code plan now shows what is merged and what the first trial found.

## Changes

- [`docs/claude-code.md`](https://github.com/Reality-Rode/core/blob/docs/claude-setup-guide-cc15/docs/claude-code.md) is new. It covers what you need, installing once, turning it on for a project, a first session, optional extras, updating and removing.
- [`README.md`](https://github.com/Reality-Rode/core/blob/docs/claude-setup-guide-cc15/README.md) links to it from "Start here" and from the Claude Code section.
- [`dashboard/README.md`](https://github.com/Reality-Rode/core/blob/docs/claude-setup-guide-cc15/dashboard/README.md) uses `npm ci`. `npm install` could change a tracked file and get in the way of a later update.
- [`claude-code-compatibility.md`](https://github.com/Reality-Rode/core/blob/docs/claude-setup-guide-cc15/docs/plans/claude-code-compatibility.md) has the trial's results and corrected status lines.

## Why

CC-15 in the Claude Code plan. The steps were spread over three pages.

The guide describes how roles start after [pull request 160](https://github.com/Reality-Rode/core/pull/160), so merge that one first.

## Subsystem Impact

Documentation only.

## Verification

- On Windows, a fresh copy from GitHub in a folder with a space in its name installed with the guide's commands. Its install and removal steps for a project worked in PowerShell, with a separate Claude Code settings folder.
- With the owner's approval, ten small tasks ran in real Claude Code 2.1.358 sessions with the first version of pull request 160. All ten were recorded once, and eight did what was asked. The other two needed an answer from a user, which the trial could not give.
- The dashboard installed and opened from the same fresh copy, and listed the sessions from the trial.
- Not tested: macOS, and the trust question and `/realityrode:check` typed by hand.
