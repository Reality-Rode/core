## Summary

When a Studio session records its work, Reality Rode now traces the commits that arrived during its step to the sessions that made them, and names the commits that no session made. This is information only. It never fails a record.

## Changes

- `session_commits.py` compares the commits since the step began with Git's log for that folder. Commits made there are remembered on the session. The others are looked up among the organization's sessions.
- `session_hook.py` saves the result under `commits` in the run record. It adds a line to the reason when a commit has no session, or when Git keeps no log for the folder.
- `docs/studio-worktrees.md` explains what is linked and what is not.

## Why

A session could bring in finished commits and pass, and nothing showed whether any session had built them.

## Subsystem Impact

Studio records only. Other organizations and all pass or fail results are unchanged.

- Rebased and cherry-picked commits show as having no session. A squashed commit counts as the work of the session that commits it.
- A commit made in a shared folder can be counted for more than one session that is open there.
- Sessions recorded before this change have no commits saved, so their work shows as having no session.
- Reviews and tests are not linked to commits yet, and the dashboard has no view of its own for this.

This is stacked on [#198](https://github.com/Reality-Rode/core/pull/198) and stays a draft until that is merged.

## Verification

On Linux with Python 3.13:

- The 5 new tests use real worktrees: a recorded import, commits with no session, merges, a cherry-pick, a folder with no Git log and a long list.
- `pytest` in `packages/pipeline`: 3,830 passed, 33 skipped, 8 failed. The same 8 fail in this environment without the change.
- `python -m pipeline.ci_gate`: passed.

**Not run:** the `workflow preview` step from `AGENTS.md` stopped with `REFUSE_ROLLOUT`, because it needs a local organization rollout. Nothing was tried on Windows or on Promethea's real project.
