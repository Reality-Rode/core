## Summary

A Studio session can now work in its own Git worktree of the project, so parallel sessions no longer have to work without one. Each session is checked only against its own worktree, and its records go to the same organization as before. Separate clones are still refused.

## Changes

- `studio_worktrees.py` recognizes a worktree by reading Git's own files. The worktree and the project's repository must name each other, so a clone, a copied folder or a forged pointer is refused.
- `session_hook.py` accepts `--repo <worktree>` when a session starts and keeps that folder for the whole session, across handoffs and rework. The reply names the folder. A command run from a worktree without `--repo` still uses the project folder, and now says so.
- `team_directories.py` gives a worktree the same organization and team as its project. A worktree that is another organization's project folder is refused.
- `review_links.py` reads the files from the author's own worktree, wherever the reviewer works.
- `claude_hook.py` checks edits against the session's worktree, for Claude Code and Codex. `usage.py` counts Codex tokens there, and `guide_session.py`, `showcase.py` and `project_runtime.py` accept it.
- `docs/studio-worktrees.md` explains how to start, bring the work in, and the limits.

## Why

Studio accepted only the project folder. Parallel threads therefore built in private copies with no session, or failed for each other's files in the shared folder.

## Subsystem Impact

Studio admission, records, handoffs, reviews and token use. Other organizations behave as before.

- **Bringing work in still changes the shared project folder.** Other sessions open there can fail their next check. The guide says to keep only short sessions there.
- A worktree under an assigned project folder, such as `.claude/worktrees`, used to be checked as the project folder without a warning. It is now checked itself. A session that was open there before the update must be started again.
- If a worktree is removed before its session is recorded, the session cannot be recorded until the worktree is back.

This is stacked on [#173](https://github.com/Reality-Rode/core/pull/173) and [#179](https://github.com/Reality-Rode/core/pull/179) and stays a draft until both are merged.

## Verification

On Linux with Python 3.13:

- The 15 new tests use real worktrees, a clone, a copied folder and a forged pointer. They cover records, limits, handoffs, reviews, teams, a removed worktree and Codex token use.
- `pytest` in `packages/pipeline`: 3,818 passed, 33 skipped, 9 failed. The same 9 fail in this environment without the change.
- Two test files and `python -m pipeline.ci_gate` did not run here because the `openai-agents` package is not installed. GitHub's checks run them.

**Not run:** the `workflow preview` step from `AGENTS.md` stopped with `REFUSE_ROLLOUT`, because it needs a local organization rollout. Nothing was tried on Windows or on Promethea's real project.
