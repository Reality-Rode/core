## Summary

An organization's owner can list files that the project's tools write by themselves, such as Unity's settings files. A change to one of them is still shown in the record, but no longer fails a session.

## Changes

- [`packages/knowledge/src/knowledge/org_schema.py:L84`](https://github.com/Reality-Rode/core/blob/feat/tool-written-files/packages/knowledge/src/knowledge/org_schema.py#L84) adds `tool_written_files` to `org.yaml`: up to 50 exact files. Patterns, paths that leave the project and names that Windows reads differently are refused.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L672`](https://github.com/Reality-Rode/core/blob/feat/tool-written-files/packages/pipeline/src/pipeline/git_enforcement.py#L672) puts a changed file from the list under `external.tool_written` and names it in the reason. The file must be a plain file on disk and in Git.
- [`packages/pipeline/src/pipeline/session_hook.py:L114`](https://github.com/Reality-Rode/core/blob/feat/tool-written-files/packages/pipeline/src/pipeline/session_hook.py#L114) reads the list for records, handoffs and rework. Only files that were listed when the session started count.
- [`packages/pipeline/src/pipeline/git_attribution.py:L120`](https://github.com/Reality-Rode/core/blob/feat/tool-written-files/packages/pipeline/src/pipeline/git_attribution.py#L120) finds reported writes that don't say where. A session that reports one can't use the list until its next step. Other Windows spellings of a listed file count as reporting it, and a refused record still keeps what it reported. If a report names several files, each must be clear.
- `docs/tool-written-files.md` explains the list and its limits.

## Why

Unity writes some settings files when it first opens a project. No session reports that change, so it failed every open session that is not allowed to change those files. People then had to undo the change and record again.

## Subsystem Impact

- **This loosens a check.** A session that changes a listed file without reporting it now passes. The record still names the file.
- Without a list, nothing changes. This pull request lists no files for any organization.
- These still fail: a change to any other file, a change that the session reports making outside its assigned folders, and a listed file that was deleted, replaced by a link or made executable, on disk or in Git.
- A handoff still needs a new record if a listed file changed after the last one.
- The Organization Manager's own sessions don't use the list.
- An older version refuses an `org.yaml` that has the list. Update every copy that reads the organization before adding it.

## Verification

- New tests cover sessions with and without assigned folders, new and committed files, other changes, reported changes in several spellings, unclear reports, files deleted, linked or made executable on disk or in Git, a list changed during a session, handoffs and refused names.
- The full pipeline suite passes on Linux: 4,445 passed, 73 skipped. The knowledge package passes too: 69 passed.
- Not tried with a real Unity project.
