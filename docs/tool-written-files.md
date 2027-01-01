# List files that your tools write

Some tools change project files by themselves. Unity, for example, writes settings files when it first opens a project. Nobody records such a change, so it fails every session that is open and is not allowed to change that file.

The organization's owner can list these files in the organization's `org.yaml`, in its records folder:

```yaml
tool_written_files:
  - ProjectSettings/PackageManagerSettings.asset
```

A change to a listed file then does not fail a session. The record still shows it, in the reason and under `git_check.external.tool_written`. The list applies from the next record, also for sessions that are already open. If a listed file changes between the record and the handoff, record again first.

**List as few files as possible.** A listed file is no longer protected: if a session changes it without reporting that, the session passes too. Never list code, or files that set permissions or give instructions, such as `AGENTS.md`.

## What still fails

- A change to any other file by an unknown author.
- A change that the session itself reports making, unless the file is in its assigned folders.
- A listed file that was deleted or replaced by a link.

## Rules for the list

- Name each file exactly as Git does, relative to the project and with forward slashes. Folders and patterns such as `*.asset` are refused.
- It holds up to 50 files.
- **Update every Reality Rode copy that reads these records before you add the list.** An older version refuses an `org.yaml` with a setting that it does not know, and then the whole organization stops working there.
- The [Organization Manager](organization-manager.md) can't use the list. Its own sessions are checked as before.
