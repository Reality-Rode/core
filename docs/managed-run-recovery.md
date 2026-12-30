# Recover a session or managed run

In local Studio, open a staged proposal and look under **Runs and sessions
blocking promotion**. Approval uses the same dependency checks. A managed
run can depend on a changed workflow, role or policy through its saved steps,
the current workflow or the organization configuration pinned by the run. A
direct session can depend on an edited workflow or a role in its active
assignment. Choose **Review blockers in All teams** if the current selection
hides a blocker. **Could not check blockers** means the lookup failed. Use
**Refresh blockers** to check again before approving.

Add a live workflow to a team through **Add to team** in its proposal.
The team derives its roles from its linked workflow steps. To assign a role
to the team, include it in one of those steps.

## Close a stuck direct session

Finish active sessions in their original chat when possible. For a stuck
session, choose **Inspect session in Run history** from the blocker or open
**Teams and workflows → Run history → Open sessions**. The local owner can select the
session, check its workflow and team, then choose **Cancel session** and
confirm. Sessions without a team appear under **All teams**. If the session
changed after it was listed, choose **Refresh sessions** and review it again.

The history shows the session as cancelled. Local session commands will
refuse to continue it. Work already running outside RealityRode may still
finish there. Return to the proposal and use **Refresh blockers** to check
whether you can promote it.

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
