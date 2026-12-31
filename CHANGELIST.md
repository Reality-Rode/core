## Summary

Clear requests for a change in Claude Code, such as "Rename this function" or "Update the README", start with a role that may edit files.

## Changes

- [`claude_hook.py`](https://github.com/Reality-Rode/core/blob/fix/claude-first-role/packages/pipeline/src/pipeline/claude_hook.py): when the chosen role may not edit, the session starts as the implementer if the first message or new task opens by asking for an edit.
- Many words that suggest a limit, a question, a review or a plan keep a read-only role that was already chosen, even if the user did want an edit. The user can then change the role with one approval, as before.
- A session with assigned paths and an organization without an implementer keep the role they had.

## Why

Found in the CC-15 trial. When a message named no role, the session started as the planner and refused the edit the user had just asked for.

This gives such requests edit rights that they did not have before. An agent without its own role gets its parent's role, so it can edit too. Claude Code's own permission settings still apply to every edit.

## Subsystem Impact

Claude Code sessions only. Role suggestions for other providers are unchanged.

## Verification

- An independent review, repeated for each version, found messages that gained edit rights although they ruled edits out. The rule is now a short list of opening verbs with many exceptions, and the review's examples are tests of that rule.
- Not changed here: the shared role suggestion already picks the implementer for messages such as "Fix the totals. Dry run only."
- With the owner's approval, ten small tasks ran in real Claude Code sessions with the first version. All ten were recorded once, and eight did what was asked. The final version was tested offline only.
- Full pipeline suite on Windows, before the last small word changes: 2,743 passed, 3 skipped. After them, all 201 Claude hook tests passed.
