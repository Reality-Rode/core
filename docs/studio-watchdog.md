# Watchdog in Studio

On the local Studio page, hover over the **Watchdog** shield in the lower-right
corner to preview the panel. Click, tap, or activate it with Enter or Space to
keep the panel open. Use its close button, Escape, or click outside to dismiss it.
The badge counts current warnings and stops in the selected scope. An exclamation
mark indicates a refresh error.

A warning allows work to continue. A stop requires the agent to save work,
compact or reset its context and acknowledge the reset. The panel shows the
session, role, workflow, reason, last check time, context estimate and next
action. It refreshes every 15 seconds while Studio is visible. It reads saved
session decisions, with process activity between checks unknown.

## Adjust a role

Expand **Watchdog limits**, choose the workflow and role, and save the warning
threshold, reset threshold and monitor interval. Set the warning low enough to
finish a save before the reset threshold. Keep the reset threshold below the
model's usable context window, allowing room for instructions and the response.

Settings apply to the selected organization's workflow and role at the next
Watchdog update, including open tickets. Teams sharing that workflow and role
share the settings. **Reset to defaults** restores the workflow configuration.
After you raise a warning limit, a token-only warning with a recorded context
below the new limit moves to **Previous warnings** in the shield and drops out
of its count. The recorded decision remains available there until the next check.
The fallback is 100,000 tokens for warnings, 150,000 for resets and 5 turns
between routine monitor checks. The editor accepts whole numbers with
0 < warning < reset ≤ 1,000,000 and an interval of 5–10 turns. Deterministic
checks run on every update. Changing the interval does not delay a stop.
A profile cannot clear a stop, change the monitor's role, expand file permissions,
disable loop detection or change the provider's context window.

These controls cover session-hook workflows and individual tickets. Managed
workflows have their own controller and recovery commands. Profiles are local
runtime data in the organization's `data/watchdog-profiles` directory.
No role, policy or template is rewritten.

## Resume an interrupted ticket

1. Save the editable source and record a short milestone note before compaction.
   A warning or stop automatically records session metadata and keeps the most
   recent note. The agent supplies creative details. Studio does not save Blender
   files or infer outstanding defects.
2. Compact or reset the context in the agent host. Then run the commands below
   from the original assigned directory with the project's Python interpreter.
   Keep the same session ID, organization, repository and assignment. The
   acknowledgment is the agent's attestation that compaction has occurred.
3. Read the returned `watchdog_checkpoint` and current role pack. On a policy
   refresh, review `pack_changes` and the updated requirements before proceeding.
   Revalidate the work if a policy changed. An invalidated permission requires
   reassessment by the team owner.
4. Retry `record` with the actual actions and validation result. An individual
   ticket stays with its owner. Workflow rework is reserved for workflow gates.

```powershell
python -B -m pipeline.session_hook watchdog --session example-art --ack-reset
python -B -m pipeline.session_hook admit --session example-art --task "Resume the assigned model"
```

## Report progress during long operations

An integration can send this JSON to `watchdog --telemetry-json` or
`record --telemetry-json`. Report stable job arguments and the actual count of
completed units. Keep credentials, file contents and transcripts out of notes.

```json
{
  "events": [
    {"tool": "render", "args": {"job": 42}, "progress": {"done": 7, "total": 12}}
  ],
  "checkpoint": {
    "revision": "v06",
    "phase": "fit review",
    "current_master": "model-v06.blend",
    "completed": "Rig and shoulder weights",
    "remaining": "Check sleeve clearance",
    "validation": "Reimport passed",
    "next_action": "Compare the bent elbow views"
  }
}
```

Each checkpoint field is optional and accepts up to 400 characters. Later
notes update individual fields. The note stays in the local session and is
excluded from the Studio status response and monitor payload. Increasing
`done` with the same `total` on a render, bake, export or validate poll counts
as progress. Unchanged, regressing or failed calls still count toward the
repetition limit. Fan-out, token and circular edit checks remain independent.
Missing context is displayed as unknown. Cumulative input across multiple
requests is unsuitable as a measure of the active context.

## Diagnose recording failures

Watchdog status and verification results are separate. A record can contain a
successful validation and a Watchdog stop. A `git-verification` fault means
Git could not verify the checkout. Check `git_check.diagnostic` and its reasons.
For `snapshot-changed`, let the writers finish and retry on the same session.
For `git-timeout`, check the named Git operation. For unavailable files, check
access and finish saving. A missing committed baseline or worktree mismatch
requires restoring the original checkout or arranging a new reviewed assignment.
An `assigned-paths` violation requires reconciling the changed files with their
owner. Do not rebaseline the session to hide a failed check.
