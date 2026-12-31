## Summary

When a Studio session records its work, Reality Rode now traces the commits that arrived during its step to the sessions that made them, and names the commits that it can't trace to one. This is information only. It never fails a record.

## Changes

- `session_commits.py` reads the part of Git's own log that was added for the folder since the step began. Commits made there are remembered on the session. The others are looked up among the organization's sessions.
- `session_hook.py` notes where that log ends when a step starts, and saves the result under `commits` in the run record. It adds a line to the reason when a commit can't be traced to a session, or when the log is incomplete.
- `docs/studio-worktrees.md` explains what is linked and what is not.

## Why

A session could bring in finished commits and pass, and nothing showed whether any session had built them.

## Subsystem Impact

Studio records only. Other organizations and all pass or fail results are unchanged.

- A cherry-picked commit, a patch applied with `git am`, or someone else's commit in a rebase, is named once and then counts as the session's that copied it. A squashed commit counts as the work of the session that commits it.
- A commit made in a shared folder can be counted for more than one session that is open there.
- Work recorded before this change can't be traced. A session that was already open says that the log is incomplete if it has new commits.
- Reviews and tests are not linked to commits yet, and the dashboard has no view of its own for this.

This is stacked on [#198](https://github.com/Reality-Rode/core/pull/198) and stays a draft until that is merged.

## Verification

On Linux with Python 3.13:

- The new tests in `test_session_commits.py` use real worktrees. They cover recorded and unrecorded imports, earlier commits, amending, reverting, merges, rebases, cherry-picks, applied patches, another text encoding, handoffs and an incomplete log.
- `pytest` in `packages/pipeline`, installed as in GitHub's checks and run as an ordinary user: 3,880 passed and 34 skipped.
- `python -m pipeline.ci_gate`: passed.
- An independent review found that commits from before a session counted as its own, and that some kinds of commit were misjudged. A second look found a few more such cases. These are fixed and tested.

**Not run:** the `workflow preview` step from `AGENTS.md` stopped with `REFUSE_ROLLOUT`, because it needs a local organization rollout. Nothing was tried on Windows or on Promethea's real project.
