## Summary

A task file for Grok Bot or another assistant can now use a Git worktree of a Studio project when the organization is named.

## Changes

- `task_file.py` accepts the project folder's registered worktrees for a Studio organization. Separate clones are still refused, and the message now names the worktrees as an option.
- The command now checks the organization that the job will be recorded in, which is the one the folder is assigned to. Before, it checked the saved one. If they differ, the reply has a warning. A folder that the assigned organization can't check is refused before a session is created.
- The reply names the organization in `org_id`. A settings file with broken YAML gives a normal error reply.
- `docs/other-assistants.md` says which organizations accept a worktree.

## Why

Studio sessions accept worktrees since [#198](https://github.com/Reality-Rode/core/pull/198), but the task file command still refused them with `--org`. Without `--org`, it already accepted one through the project's assigned team. A review of the Promethea project noticed that the guide disagreed with this.

## Subsystem Impact

Only the task file command. Other named organizations still accept only their own repository folder. As before, no file is written if the job would be checked in another folder.

## Verification

On Linux with Python 3.13:

- A new test uses a real worktree, with and without `--org`. It checks that an edit there is reported when the job is recorded, and that a clone is refused.
- New tests cover two organizations that share a repository, a worktree inside another organization's folder, and broken settings.
- `pytest` in `packages/pipeline`, installed as in GitHub's checks and run as an ordinary user: 4,353 passed, 73 skipped.
- An independent review ran the command on Windows with made-up projects. It found that the wrong organization could be checked, which is fixed.

**Not run:** nothing was sent to Grok Bot, and nothing was tried on Promethea's real project.
