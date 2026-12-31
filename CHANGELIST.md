## Summary

One command writes a ready-to-send task file for an assistant that has no RealityRode plugin, such as Grok Bot. The file carries the role's instructions, and the job gets a record. Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/task_file.py:L115`](https://github.com/Reality-Rode/core/blob/feat/task-file/packages/pipeline/src/pipeline/task_file.py#L115) admits the job, writes the file and returns warnings, including one for a file longer than `--limit`. It also returns a short message to send, which says where to read the file.
- [`packages/pipeline/src/pipeline/task_file.py:L67`](https://github.com/Reality-Rode/core/blob/feat/task-file/packages/pipeline/src/pipeline/task_file.py#L67) puts the task, commit, allowed folders and result path before the role instructions. The last line shows whether the file was cut off.
- [`packages/pipeline/src/pipeline/task_file.py:L51`](https://github.com/Reality-Rode/core/blob/feat/task-file/packages/pipeline/src/pipeline/task_file.py#L51) refuses a folder whose edits the organization would not check.
- [`packages/pipeline/tests/test_task_file.py`](https://github.com/Reality-Rode/core/blob/feat/task-file/packages/pipeline/tests/test_task_file.py) covers the command with made-up projects.
- [`docs/other-assistants.md`](https://github.com/Reality-Rode/core/blob/feat/task-file/docs/other-assistants.md) explains how to prepare, send, check and record a job. The README links to it.

## Why

Grok Bot has no documented session hooks or project instruction files, so RealityRode can't add a role to its work automatically. Copying the instructions by hand is slow and easy to get wrong.

## Subsystem Impact

This adds `python -m pipeline.task_file`. It sends nothing and calls no model. Admission and recording are unchanged. Edits by such an assistant are **not** stopped, only reported when the job is recorded.

## Verification

- 21 new tests pass on Linux: a review, a coding job with an edit outside its folder, each warning, refused requests, existing files, standard input and organizations that check another folder.
- A code review reported two problems. One was real and is fixed: a named organization checks edits only in its own repository. The other did not hold.
- A real Grok Bot accepted one task file sent as a message, but returned no result. It reportedly arrived cut off. The short message is not tested with a real Grok Bot.
