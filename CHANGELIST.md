## Summary

A clear request for a change, such as "Rename this function", now starts with a role that may edit files for every provider. A message that rules edits out, such as "Dry run only", never does. Before, only Claude Code had the first part. Fixes [#161](https://github.com/Reality-Rode/core/issues/161).

## Changes

- [`packages/pipeline/src/pipeline/edit_requests.py:L1`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/edit_requests.py#L1) holds the rule: one check for a clear request for a change, taken from the Claude Code hook, and a new check for messages that rule out every edit. A limit on part of the work, such as "don't change the tests", does not count.
- [`packages/pipeline/src/pipeline/session_hook.py:L1482-L1546`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/session_hook.py#L1482-L1546) applies the rule to the role suggestion. Studio, assigned paths, agents and organizations without an implementer gain no edit rights. A named role is kept, unless the message rules out edits and that role may edit.
- [`packages/pipeline/src/pipeline/session_hook.py:L1711`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/session_hook.py#L1711) uses it in admission. The first 200 characters choose the ordinary role, as in Claude Code, so a log pasted below a question does not. The whole message is checked for limits, but in a pasted log only instructions such as "Don't change anything" count. Studio and directory teams can still name a role anywhere, and role names in pasted text no longer stop admission there. Repeating the same request in a session keeps its role.
- [`packages/pipeline/src/pipeline/session_hook.py:L1064`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/session_hook.py#L1064) no longer hangs on a message with thousands of blank lines.
- [`packages/pipeline/src/pipeline/claude_hook.py:L227`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/claude_hook.py#L227) no longer has its own copy, and passes the whole message to admission. Prompts are still not saved.
- [`packages/pipeline/src/pipeline/project_onboarding.py:L32`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/src/pipeline/project_onboarding.py#L32) tells agents to keep the user's verb and limits in the task summary, because the summary chooses the role. Installed project instructions will show an update.
- [`packages/pipeline/tests/test_edit_requests.py:L1`](https://github.com/Reality-Rode/core/blob/fix/shared-first-role/packages/pipeline/tests/test_edit_requests.py#L1) runs the request lists from [#160](https://github.com/Reality-Rode/core/pull/160), and many new ones, for `openai`, `xai` and `anthropic`.

## Why

The role decides who may edit. Sessions from Codex and other hosts refused the edit the user had just asked for, and "Fix the totals. Dry run only." started as the implementer for everyone.

## Subsystem Impact

Session admission and the `suggest-role` command, for every provider. Role matching itself (`suggest_role`) and its routing cases are unchanged.

- For messages over 200 characters, providers other than Claude Code now choose the ordinary role from the opening only. In a directory team, text below the opening can't add edit rights.
- An unusual wording of a limit can still be missed, and some ambiguous messages, such as "Fix the crash in read-only mode", are treated as a limit. So is a bare line such as "No changes." in pasted output. Output pasted below a line that starts with "On", "For" or "Re" can still choose the role. The user can change the role.

## Verification

On Linux with Python 3.13:

- `pytest -n4` in `packages/pipeline`: 3,205 passed, 20 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change. After the last small corrections, the 475 tests for role choice, sessions and the Claude Code hook passed.
- `python -m pipeline.ci_gate`: passed, with the routing cases unchanged.
- An independent review, repeated twice after fixes, tried more than 400 messages of its own. It found requests that got edit rights although they ruled edits out, and long pasted text that chose the role. Those are fixed and are now tests. The last review found nothing blocking. A later review of a branch built on this one found a few problems with pasted text, which are fixed and tested too. A few wordings, such as "Run it by me first", are still missed.

Not run: real Codex or Claude Code sessions, because they cost money.
