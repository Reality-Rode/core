# Credit changes in a shared checkout

Design for [#148](https://github.com/Reality-Rode/core/issues/148). It extends the attribution from [#83](https://github.com/Reality-Rode/core/issues/83).

## Problem

The Git check compares the whole checkout between the start of a session's step and its record. It credits another session's recorded edits only when the checked session is read-only and the organization is not a Studio organization. Every other session is blamed for changes that others made.

## Rules

A change outside what a session may edit falls into one of three groups:

| Group | Evidence | Field in `git_check` | Result |
| --- | --- | --- | --- |
| Another session's | A receipt from that session leads from this session's baseline to exactly the current file | `external.authorized_writer` | Not held against this session |
| Declared | This session reported writing the path during the step | `declared` | Violation |
| Unknown | Neither | `ambiguous` | Not verified, so the record does not pass. The reason says that the author is unknown |

- A receipt is written only when a session with assigned paths records a passing outcome, and only for paths that it reports writing inside those paths. This is the rule from #83, now for every role that may edit and for Studio.
- Changes by an unknown author fail a record, but the session still gets its receipt. Otherwise two unfinished sessions could never clear each other. After both have recorded, each records again and passes. A session with a declared violation gets no receipt.
- A record that does not pass for another reason leaves the writer's starting point alone, so a corrected record can still earn the receipt.
- A reported write counts however the path is written, such as `./src/a.py`, another case or a whole folder. A read-only session that reports any write gets no credit from others in that step.
- If a file changed after its writer recorded it, and this session's record found that change, a later record of that content by the writer does not clear it, also not as a step in a longer history. If the writer never records that content, its next recorded change clears the path.
- An overwrite changes the file, so the receipt no longer matches and the change is unknown or declared.
- A receipt never covers a path that the checked session declared, even in an earlier turn of the step.
- A commit moves HEAD, and a receipt does not prove who made a commit. Changes are then unknown, as before.
- Studio keeps its passive Git commands. Receipts go to the organization's data folder, not to the checkout.

## Warning at admission

Admission names other sessions of the organization that use the same checkout: those active in the last hour, and those from the last day that have not recorded yet. A Claude Code session is not warned about its own agents and earlier tasks. The warning blocks nothing. A separate worktree for each session is still the best protection.

## Limits

- An unfinished session has written no receipt, so its changes are unknown until it records.
- Sessions without assigned paths write no receipts.
- A session that starts while another has unrecorded edits to a file does not get credit for later changes to that file.
- A writer that first records a change without naming its path can't name it later.
- Deletions and links are never credited.
- Receipts rest on what sessions report. If the writer reports a change that another session made inside the writer's paths, and the other session has not recorded or tried to hand off since, the check can't tell. A repeated record by the writer looks the same as a real second edit.
- A writer's second edit stays unknown to a session that recorded between that edit and the writer's record. A handoff or a new session starts afresh.
- Organizations don't share receipts or warnings.
