## Summary

Let each role keep its own methods, and record which one each session used.

## Changes

- [`packages/pipeline/src/pipeline/methods.py`](https://github.com/Reality-Rode/core/blob/feat/role-methods/packages/pipeline/src/pipeline/methods.py) stores methods by team and role, with every revision, the session that wrote it, each use and each step result. Records can only be added.
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/role-methods/packages/pipeline/src/pipeline/session_hook.py) adds the `method` command, shows a role its methods at admission and saves the chosen method and revision with each recorded turn.
- [`packages/pipeline/src/pipeline/guide_library.py`](https://github.com/Reality-Rode/core/blob/feat/role-methods/packages/pipeline/src/pipeline/guide_library.py) can open the exact Guide revision that a method cites, unless it was withdrawn.
- [`packages/pipeline/src/pipeline/claude_hook.py`](https://github.com/Reality-Rode/core/blob/feat/role-methods/packages/pipeline/src/pipeline/claude_hook.py) moves the Methods section to a file when a role's instructions are too long for Claude Code. Review instructions are no longer cut together with the last optional note.
- [`packages/pipeline/tests/test_methods.py`](https://github.com/Reality-Rode/core/blob/feat/role-methods/packages/pipeline/tests/test_methods.py) covers ownership, revisions, permanent records and refused input. [`docs/methods.md`](https://github.com/Reality-Rode/core/blob/feat/role-methods/docs/methods.md) explains the commands.

## Why

Guides hold knowledge that a team shares. Nothing held a role's own way of doing a job, so what one session learned was lost to the next. Scoring a way of working also needs a record of which one was used. This is the second step after recording returned work.

**Please check this choice.** A role creates and revises its methods without approval, but a revision cannot remove a step yet. Removing a check is meant to need a reviewer's agreement, and that agreement does not exist yet.

## Subsystem Impact

Legacy session admission and recording, Guide reads and the Claude Code hook. A role without methods gets the same instructions as before. Methods grant no permissions. Managed runs and experiments do not use them. There is no score, introspection or Studio page yet.

## Verification

- The pipeline test suite passes, including 15 new tests.
- A method was created, chosen, recorded and dropped after completion through the command line in a disposable copy of the default organization.
- Not yet tried by a live role. The new tests have not run on Windows.
