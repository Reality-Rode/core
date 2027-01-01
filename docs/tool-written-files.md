# List files that your tools write

Some tools change project files by themselves. Unity, for example, writes settings files when it first opens a project. Nobody records such a change, so it fails every session that is open and is not allowed to change that file.

The organization's owner can list these files in the organization's `org.yaml`, in its records folder:

```yaml
tool_written_files:
  - ProjectSettings/PackageManagerSettings.asset
```

A change to a listed file then does not fail a session. The record still shows it, in the reason and under `git_check.external.tool_written`. A file counts for sessions that start after you list it, so that a session can't excuse its own change by adding to the list. Removing a file works at once. If a listed file changes between the record and the handoff, record again first.

**List as few files as possible.** A listed file is no longer protected: if a session changes it without reporting that, the session passes too. Never list code, or files that set permissions or give instructions, such as `AGENTS.md`.

## What still fails

- A change to any other file by an unknown author.
- A change that the session itself reports making, unless the file is in its assigned folders. This also holds if the report names only the file without its folder.
- A change in a session that reports a write without a path that can be found, until its next step. A name with `~` and a digit, such as `notes~1.txt`, and a file elsewhere with the same name as a listed file count as unclear too.
- A listed file that was deleted, replaced by a link or made executable, on disk or in Git. A file that Git already stores as executable can't use the list.

## Rules for the list

- Name each file exactly as Git does, relative to the project and with forward slashes. Patterns such as `*.asset` are refused. A folder's name has no effect.
- It holds up to 50 files.
- **Update every Reality Rode copy that reads these records before you add the list.** An older version refuses an `org.yaml` with a setting that it does not know, and then the whole organization stops working there.
- The [Organization Manager](organization-manager.md) can't use the list. Its own sessions are checked as before.
