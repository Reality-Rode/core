---
name: complete
description: Record the current RealityRode task with its outcome. Use when the task is finished or the user stops it.
argument-hint: "[passed | failed | unknown]"
---

# Complete the RealityRode task

The user's outcome, if any: $ARGUMENTS

A record needs an outcome and the evidence for it.

| Outcome | Use it when |
| --- | --- |
| `passed` | A check that covers the task ran in this session and succeeded. |
| `failed` | A check failed, or the task can't be done. |
| `unknown` | Nothing was checked, or the evidence is unclear. |

1. Name the evidence: the command or observation, and its result. A finished edit or your own review is not evidence that it works.
2. If the user asked for `passed` and there is no evidence, say what is missing. Offer to run the check, or use `unknown`.
3. Run the `complete` command from the RealityRode session notes with that outcome and a short name for the work. If those notes are missing, RealityRode is not active here. Say so and suggest `/realityrode:check`. Do not make up a role or a session ID.
4. Tell the user the recorded outcome and its evidence. If the command fails, report that the task was not recorded.
