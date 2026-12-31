## Summary

A Studio session can now work in its own Git worktree of the project, so parallel sessions no longer have to work without one. Each session is checked only against its own worktree, and its records go to the same organization as before. Separate clones are still refused.

## Changes

- `studio_worktrees.py` recognizes a worktree by reading Git's own files. The worktree and the project's repository must name each other, so a clone, a copied folder or a forged pointer is refused.
- `session_hook.py` accepts `--repo <worktree>` when a session starts and keeps that folder for the whole session, across handoffs and rework. The reply names the folder. A command run from a worktree without `--repo` still uses the project folder, and now says so.
- `team_directories.py` gives a worktree the same organization and team as its project. A worktree that is another organization's own project folder keeps belonging to that organization.
- A record fails if the session reports writing to the project folder or another worktree, which its own Git check can't see.
- `review_links.py` reads the files from the author's own worktree, wherever the reviewer works.
- `claude_hook.py` checks edits against the session's worktree, for Claude Code and Codex. `usage.py` counts Codex tokens there, and `guide_session.py`, `guide_cli.py`, `showcase.py` and `project_runtime.py` accept it.
- `docs/studio-worktrees.md` explains how to start, bring the work in, and the limits.

## Why

Studio accepted only the project folder. Parallel threads therefore built in private copies with no session, or failed for each other's files in the shared folder.

## Subsystem Impact

Studio admission, records, handoffs, reviews and token use. Organizations that use other repositories behave as before.

- **Bringing work in still changes the shared project folder.** Other sessions open there can fail their next check. The guide says to keep only short sessions there.
- A worktree under an assigned project folder, such as `.claude/worktrees`, used to be checked as the project folder without a warning. It is now checked itself. A session that was open there before the update must be started again.
- A worktree outside the project folder used to have no team, and commands there went to the default organization. They now go to the project's organization and team. Naming a different organization with `--org` is refused, as it already is in the project folder. A session that started there before the update stays in its organization and can still be recorded.
- If a worktree is removed before its session is recorded, the session cannot be recorded until the worktree is back.

This builds on [#179](https://github.com/Reality-Rode/core/pull/179), which is merged.

## Verification

On Linux with Python 3.13:

- The new tests in `test_studio_worktrees.py` use real worktrees, a clone, copied folders and forged pointers. They cover records, limits, handoffs, reviews, teams, a second organization, guides, a removed worktree and Codex token use.
- `pytest` in `packages/pipeline`, installed as in GitHub's checks and run as an ordinary user: 3,880 passed and 34 skipped. That run was on [#201](https://github.com/Reality-Rode/core/pull/201), which contains this change. The tests for this change also pass on this branch alone.
- An independent review found that a worktree which is another organization's project folder was given to the wrong organization, and several smaller problems. A second look found that two of the fixes stopped older sessions from being recorded. All of these are fixed and tested.

**Not run:** the `workflow preview` step from `AGENTS.md` stopped with `REFUSE_ROLLOUT`, because it needs a local organization rollout. Nothing was tried on Windows or on Promethea's real project.
