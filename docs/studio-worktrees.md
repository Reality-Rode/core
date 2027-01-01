# Give each Studio session its own worktree

Several sessions can work on one Studio project at once, each in its own [Git worktree](https://git-scm.com/docs/git-worktree). A session is then checked only against its own worktree, so it does not fail for files that others changed. Its records go to the same organization as always.

## Start

Create a worktree outside the project folder, then name it when the session starts:

```bash
git -C <project> worktree add <folder> -b <branch>
python -m pipeline.session_hook admit --org <organization> --session <id> --repo <folder> --task "<task>"
```

Add `--repo <folder>` to the session's later commands too. With the [Claude Code](claude-code.md) or [Codex](codex.md) plugin, start the app in the worktree instead. The plugin names the folder for you.

Keep worktrees outside the project folder. If one must be inside, such as in `.claude/worktrees`, add its folder to `.gitignore`. Otherwise Git reports it as a change and sessions in the project folder fail.

A project's team assignment also covers its worktrees. If a session starts in the project folder although you ran the command from a worktree, the reply says so.

Let the project's tools finish their first start before you start the session. If a tool such as Unity changes settings files then, commit or undo those changes first. The owner can also [list such files](tool-written-files.md).

## Bring the work in

1. Record the session.
2. Have it reviewed. A reviewer who names the author's session with `--reviews` gets the files from the author's worktree.
3. Start a new session in the project folder and merge the branch there. The first session's check does not cover the project folder.
4. Record that session, then remove the worktree.

### Commits with no session

When a session records, Reality Rode traces the commits that are new since its step began to the sessions that made them. The reason names the commits that it could not trace, and the run record keeps the counts under `commits`. This is information only and never fails a record.

- Commit before you record. A commit made after the last record is not linked.
- A cherry-picked commit, a patch applied with `git am`, or someone else's commit in a rebase, is named as not traced when the session that copied it records. After that it counts as that session's.
- A squashed commit counts as the work of the session that commits it.
- In a shared folder, a commit can count for every session that was open there.
- A repository that uses the `reftable` format has no log that Reality Rode can read, so its commits are not traced and the reason says that the log is incomplete.
- Reviews and tests are not linked to commits yet.

### Other sessions in the project folder

A merge changes the project folder for every session that is open there, and their next check can fail because of it. Keep only short sessions in the project folder.

## Limits

- A session keeps the folder that it started in. To work elsewhere, start a new session.
- The worktree must be registered with the project's repository, which `git worktree add` does. After moving one by hand, run `git worktree repair`.
- A separate clone is refused. Nothing on disk ties it to the project.
- A worktree that is another organization's project folder is refused.
- A record fails if a session in a worktree reports writing to the project folder or another worktree. Writes there that it does not report are not noticed, and neither are writes that a session in the project folder makes to a worktree.
- If the worktree is removed before the session is recorded, the session cannot be recorded until the worktree is back.
- Managed workflows and the Organization Manager still use the project folder.
