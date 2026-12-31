## Summary

Clear requests for a change in Claude Code, such as "Rename this function" or "Update the README", start with a role that may edit files.

## Changes

- [`claude_hook.py`](https://github.com/Reality-Rode/core/blob/fix/claude-first-role/packages/pipeline/src/pipeline/claude_hook.py): when the chosen role may not edit, the session starts as the implementer if a sentence in the first message or new task asks for a change. "Write tests" and "Review this and fix any bug" count.
- Questions, plans, reviews, test runs and unclear messages keep their read-only roles. So does any message that rules edits out, such as "don't change anything".
- A message that names a role, a session with assigned paths and an organization without an implementer keep the role they had.

## Why

Found in the CC-15 trial. When a message named no role, the session started as the planner and refused the edit the user had just asked for.

This gives such requests edit rights that they did not have before. An agent without its own role gets its parent's role, so it can edit too. Claude Code's own permission settings still apply to every edit.

## Subsystem Impact

Claude Code sessions only. Role suggestions for other providers are unchanged.

## Verification

- An independent review found that the first version also gave edit rights to messages such as "Explain this, don't edit anything". The rule now needs a clear request, and the review's examples are tests.
- With the owner's approval, ten small tasks ran in real Claude Code sessions with the first version. All ten were recorded once, and eight did what was asked. The final version was tested offline.
