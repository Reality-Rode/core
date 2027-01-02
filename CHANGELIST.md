## Summary

Prepare RealityRode 0.3.2 for supervised Codex work. Refs #162, #289, #291, #292, #294, #296 and #304.

## Changes

- Combine the first-assignment and role-intent fixes from #301 and #297. A setup message can leave the role open until the first assignment.
- Start Organization Manager in an unassigned folder, including an empty folder without Git. Draft in chat while team definitions and proposals remain restricted to assigned projects.
- Carry forward #295 and #299. Resume native collaboration on genuine follow-ups, validate joined child IDs and keep workers bound to their original parent task.
- Offer a short approval after the host confirms the exact displayed question. Keep numbered decisions available when several requests are pending. Redirect unsupported async approval questions to chat.
- Adapt the 13 conversations from #278 to offline hook tests. Preserve the original bytes in the Windows Git fixture from #298.
- Set the workspace, six Python packages and three plugins to 0.3.2.

## Why

A user could be assigned an editing role while asking for a plan. Recording a turn could also leave the coordinator unable to contact workers. A button could appear to grant permission even when the host only confirmed that the question was sent.

## Subsystem Impact

Role selection and child identity checks use shared hook code. Native collaboration and short approval replies are specific to Codex. Existing installations need the [updated plugin](docs/codex.md#update). The [approval guide](docs/codex-approvals.md) explains the fallback.

## Verification

- Reproduced rejection of a valid joined ID and blocked follow-ups. Exercised stale parent tasks, fixed roles, completed sessions, wrong callers and retained folder restrictions.
- Checked approval and decline, expired and altered questions, ambiguous requests, verified synchronous answers and untrusted picker responses. The offline Codex CLI uses a local scripted model.
- Replayed “Start as the Organizational Manager role” in the offline Codex CLI. The manager started and a project edit was blocked. Tested assignment changes and refusal of all six team operations in unassigned chats.
- The [13 conversations](packages/pipeline/tests/test_natural_chats.py) exercise role choices and folder requests with synthetic records. Confirm the installed desktop and its button support separately before release.
