# Recover a session or managed run

In local Studio, open a staged proposal and look under **Managed runs
blocking promotion**. Approval uses the same dependency checks. A managed
run stops for good if its rules change, so it blocks the approval. It can
depend on a changed workflow, role or policy through its saved steps, the
current workflow or the organization configuration pinned by the run. Choose
**Review blockers in All teams** if the current selection hides a blocker. **Could not check blockers** means the lookup failed. Use
**Refresh blockers** to check again before approving.

Add a live workflow to a team through **Add to team** in its proposal.
The team derives its roles from its linked workflow steps. To assign a role
to the team, include it in one of those steps.

## Change a role or workflow while sessions are open

Direct sessions never block an approval. Studio shows how many of them use the
definition.

- An open session keeps the role, policies, edit limits and step order it
  started with. Admitting the same task again does not change them.
- New sessions and new tasks use the new version. A handoff or rework starts a
  new step, so it loads the current version of the next role.
- A new task in the same open session uses the new version, but everything that
  was forbidden before stays forbidden. The Git check still covers the earlier
  edits. A handoff or a new session lifts this.
- A role change, handoff or rework outside Studio first records any edits that its old role
  forbids. The reply names that record under `previous_role_record`. If the edits can't be checked or recorded, the change is refused.
- Each session record names the versions it used under `pack_versions`.
- Permissions that the owner removes still end at once: a workflow, role or
  folder taken away from the team, and `docs_editors` or `ticket_roles` entries.
  Excluding a policy does not end a session that already has it. The session
  keeps the policy until its next step.
- To apply a change to open work at once, close its session and start a new one.

Sessions started before this version did not save the step order. They continue
from their current role in the changed workflow.

## Close a stuck direct session

Finish active sessions in their original chat when possible. For a stuck
session, open **Teams and workflows → Run history → Open sessions**. The local owner can select the
session, check its workflow and team, then choose **Cancel session** and
confirm. Sessions without a team appear under **All teams**. If the session
changed after it was listed, choose **Refresh sessions** and review it again.

The history shows the session as cancelled. Local session commands will
refuse to continue it. Work already running outside RealityRode may still
finish there.

## Continue or restart a managed run

Open **Teams and workflows → Run history → Manage workflow runs** for the
organization's other runs. The dashboard checks the saved workflow and
instructions against the current configuration when you open the panel, return
to the window, or refresh. It also rechecks once a minute while open. An
unavailable configuration is reported separately from confirmed changes.
Opening a panel never cancels or revokes a run.

1. For a live run, use **Copy recovery prompt** and paste it into the chat
   where you were working. It includes the organization and run ID. The
   recovery command reports the next safe action without dispatching work.
   Check outstanding deliveries before retrying anything.
2. To end a run, check the ID and step, then select **Cancel run** and confirm.
   Existing assignments are invalidated and history is preserved. A request
   already sent to a worker may still finish. A concurrent change requires a
   fresh review. Cancellation does not approve a proposal or undo project edits.
3. For a cancelled run, paste **Copy restart prompt** into chat. The command
   starts at the first step with the saved task and current configuration.
   It does not reuse previous approvals, results, or assignments. Repeated
   requests for the same source use one replacement ID. A conflicting snapshot
   is refused. To restart a cancelled replacement, use its own ID.

Use the installed workspace Python environment in the checkout containing the
organization. For example, these commands inspect a live run and restart a
cancelled run respectively.

```powershell
python -B -m pipeline.session_hook workflow recovery --org example --run example-live
python -B -m pipeline.run_restart --org example --run-id example-cancelled
```

For a historical ID shown with a Studio reference, use that reference with
`python -B -m pipeline.run_restart --inspect --org example --run-id REFERENCE`
to inspect recovery. The restart command also accepts a Studio reference.

If an older run has no recorded team and the workflow now has one owner,
review that assignment before adding `--team TEAM_ID` to the restart command.
An unresolved delivery must be reconciled first. See the
[operator recovery procedure](plans/workflow-v2.md) for details.

Managed run cancellation requires the local Studio session and an active operator grant
in the dashboard process. Chat recovery and restart require the operator
grant in the CLI environment. Follow the [local rollout instructions](../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization).
Keep credentials out of prompts and command arguments.

## Check a delivery after an interruption

A delivery that was sent but never confirmed shows `"action": "reconcile"` and
`"delivery_status": "unknown"` in the recovery report. Nothing is sent again
until you settle it. The report gives two values to compare with the receiver:

- `operation_id` names the delivery. It stays the same across restarts and
  across a retry after proven non-delivery.
- `payload_digest` covers the work being delivered. It changes if the accepted
  submissions or the assignment change. It leaves out role instructions and
  project files, which the controller checks separately when it sends.

First make sure the sender has stopped, because a delivery still in progress
can arrive after you look. Then look up the operation ID at the receiver and
reconcile with the matching outcome from the [operator recovery procedure](plans/workflow-v2.md#recover-an-interrupted-run).

| What the receiver shows | Status | Outcome to record |
| --- | --- | --- |
| A receipt with the same payload digest | `delivered` | `succeeded` |
| Proof that it has no receipt and no delivery in progress for the operation | `not_delivered` | `not_delivered`, which permits one retry within the budget |
| A receipt with a different payload digest | `conflict` | `uncertain`. Do not retry. Find out which work the receiver holds first. |
| No answer, an error or an incomplete receipt | `unknown` | `uncertain`. Check again later. A timeout is not proof. |

Completion handlers currently receive only the operation ID. If a receiver's
record has no payload digest, compare the delivered work with the run yourself
and record `succeeded` only if they match.

A receiver qualifies only if it saves its effect and its receipt together,
returns the original receipt for a repeat, and refuses a different payload
under a used operation ID. `python -B -m pipeline.workflow_recovery_checks`
checks this against a local synthetic receiver, including a stop just before
and just after the receiver saves. The tests also kill the sending process at
both points and send the same delivery from four processes at once.

These checks cover a synthetic receiver only. External publication stays
disabled. Before connecting a real receiver, change the controller to pass
the payload digest to its handler, and run the same checks against it.
