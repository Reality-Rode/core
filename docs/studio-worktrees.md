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

## Bring the work in

1. Record the session.
2. Have it reviewed. A reviewer who names the author's session with `--reviews` gets the files from the author's worktree.
3. Start a new session in the project folder and merge the branch there. The first session's check does not cover the project folder.
4. Record that session, then remove the worktree.

### Commits with no session

When a session records, Reality Rode looks at the commits that arrived during its step and traces each one to the session that made it. The reason names the commits that no session made, and the run record keeps the full counts under `commits`. This is information only and never fails a record.

- Commit before you record. A commit made after the last record is not linked.
- Squashing, rebasing and cherry-picking make new commits. A rebased or cherry-picked commit shows as having no session. A squashed one counts as the work of the session that commits it.
- A commit counts as a session's if it was made in its folder during its step. In a shared folder, that can include another session's commit.
- Reviews and tests are not linked to commits yet.

### Other sessions in the project folder

A merge changes the project folder for every session that is open there, and their next check can fail because of it. Keep only short sessions in the project folder.

## Limits

- A session keeps the folder that it started in. To work elsewhere, start a new session.
- The worktree must be registered with the project's repository, which `git worktree add` does. After moving one by hand, run `git worktree repair`.
- A separate clone is refused. Nothing on disk ties it to the project.
- A worktree that is another organization's project folder is refused.
- If the worktree is removed before the session is recorded, the session cannot be recorded until the worktree is back.
- Managed workflows and the Organization Manager still use the project folder.
