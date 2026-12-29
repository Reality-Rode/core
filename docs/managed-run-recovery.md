# Recover a managed workflow

In local Studio, open a staged proposal to see **Runs blocking promotion**.
The list uses the same rule as approval. A live run blocks a change when its
workflow is affected or its saved steps reference an affected role or required
policy. The check uses both current workflow definitions and older run
snapshots. Switch to **All teams** for unassigned runs. Refresh the list after
another operator changes a run.

Open **Teams and workflows → Run history → Manage workflow runs** for the
organization's other runs. The dashboard checks the saved workflow and
instructions against the current configuration when you open the panel, return
to the window, or refresh. It also rechecks once a minute while open. An
unavailable configuration is reported separately from confirmed changes.
Opening a panel never cancels or revokes a run.

## Continue or start again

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

Cancellation requires the local Studio session and an active operator grant
in the dashboard process. Chat recovery and restart require the operator
grant in the CLI environment. Follow the [local rollout instructions](../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization).
Keep credentials out of prompts and command arguments.
