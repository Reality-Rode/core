# Owner approvals for studio review queues

An owner can queue a playtest automatically for a known workflow while keeping art reviews subject to human approval. The first implementation handles **two local actions** on completed managed runs. `queue-playtest` adds a reference to the playtest inbox. `queue-art-review` adds one to the art review inbox. Each has its own configuration, budget and history.

An inbox entry identifies the approved run and artifacts by digest. It does not copy files, contact anyone, launch a player, spend money or approve a release. A queued item proves that a review was requested. Review completion and creative acceptance need separate evidence.

## What the owner controls

| Mode | Effect of proposing a completed run |
| --- | --- |
| `simulation` | Preview what the owner would review. No new delivery or observation is recorded. This is the default. |
| `observation` | Record a proposed action for review without authorizing delivery. |
| `assisted` | Wait for the operator to approve or deny the exact request. |
| `conditional` | Authorize the configured workflow ID automatically. Other workflows wait for approval. |
| `bounded` | Authorize qualifying proposals within the action's time and delivery limits. |

Automatic authorization still requires a separate delivery call. Every change of mode is an explicit operator decision. Advance one level at a time after checking outcomes in the previous mode. A passing test never increases authority. Lower the mode when confidence falls, or pause the action for an immediate stop. Neither operation removes delivered entries.

Approval covers one action and its fixed destination, organization, project, run, workflow, revision, snapshot and accepted artifact manifest. Changing the bytes, exchanging artifact identities or revising the run invalidates the request. The current policy and operator credentials must still authorize delivery. A stale configuration version, expired authority, exhausted budget or missing evidence blocks it.

## Supervised setup

Use the [local operator setup](../../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization) with an active named organization and a configured target project. Use the same checkout as the managed workflow. Keep the credential in the operator environment and keep workers out of the operator account, private storage and CLI. Run only against trusted local inputs. This pilot uses a single local operator identity. It does not establish separation of duties between two people using the same account.

The following PowerShell examples assume the repository interpreter and package paths are configured. Use a private terminal. Substitute an existing named organization and completed managed run. Keep audit reasons short and free of sensitive information. They appear in private history. Requests containing a recognized credential are refused.

```powershell
$org = 'studio-sandbox'
$job = 'reviewed-ticket-01'
$action = 'queue-playtest'
function Invoke-StudioApproval([hashtable]$Request) {
    $reply = $Request | ConvertTo-Json -Depth 8 -Compress |
        python -B -m pipeline.workflow_approvals --org $org --request-json -
    if ($LASTEXITCODE -ne 0) { throw 'Request refused. Check the current state and authority.' }
    $reply | ConvertFrom-Json
}
$state = Invoke-StudioApproval @{op='status'; action=$action}
$state
Invoke-StudioApproval @{op='propose'; action=$action; run_id=$job; expected_version=$state.version}
```

### Try one assisted decision

On a fresh action, begin by recording observations. Set an expiry in UTC within the next 24 hours and a delivery limit from 1 to 100. The example uses one hour and one delivery. Always read the current version before a configuration change.

```powershell
$until = [DateTime]::UtcNow.AddHours(1).ToString('yyyy-MM-ddTHH:mm:ssZ')
Invoke-StudioApproval @{
    op='configure'; action=$action; expected_version=$state.version; mode='observation'
    expires_at=$until; limit=1; reason='Compare requests with the manual review list'
}
$state = Invoke-StudioApproval @{op='status'; action=$action}
Invoke-StudioApproval @{op='propose'; action=$action; run_id=$job; expected_version=$state.version}
Invoke-StudioApproval @{op='history'; action=$action}
```

After checking the observations, the owner can choose assisted approval. Inspect the specific request and compare the revision and digests against the accepted work before deciding.

```powershell
Invoke-StudioApproval @{
    op='configure'; action=$action; expected_version=$state.version; mode='assisted'
    expires_at=$until; limit=1; reason='Review the next playtest before queuing it'
}
$state = Invoke-StudioApproval @{op='status'; action=$action}
$proposal = Invoke-StudioApproval @{
    op='propose'; action=$action; run_id=$job; expected_version=$state.version
}
Invoke-StudioApproval @{op='inspect'; action=$action; request_id=$proposal.request_id}
```

Run the next commands only if the operator chooses to approve and deliver. To decline instead, use `deny` in place of `approve` and stop. To cancel a queued authorization before delivery, use `revoke` with the same request ID, current version and a reason.

```powershell
Invoke-StudioApproval @{
    op='approve'; action=$action; expected_version=$state.version
    request_id=$proposal.request_id; reason='Confirmed the accepted playtest artifacts'
}
Invoke-StudioApproval @{
    op='deliver'; action=$action; expected_version=$state.version; request_id=$proposal.request_id
}
Invoke-StudioApproval @{op='inbox'; action=$action}
```

The next promotion to `conditional` requires an exact `workflow_id` in the configuration. Use an ID whose accepted outputs the operator has verified. Omit that field for all other modes. Each new configuration invalidates earlier pending authorizations. If the delivery response is lost, check the inbox and request status before taking any further action. The inbox accepts at most one item per action and run.

### Pause and restore

```powershell
$current = Invoke-StudioApproval @{op='status'; action=$action}
Invoke-StudioApproval @{
    op='pause'; action=$action; expected_version=$current.version; reason='Investigate a review mismatch'
}
Invoke-StudioApproval @{op='status'; action='queue-art-review'}
```

Inspect `history` before restoring. With the current paused version, use `restore` and a previously approved, unexpired configuration at or below the paused mode. The restored policy gets a new version. Spent deliveries stay spent and earlier requests stay invalid. Use target version zero for a fresh start in simulation.

An obsolete request can still hold a place for its run. Use `inspect` to check its version. To propose the same run again, first use `revoke` with the old request ID, the **current** action version and a reason. Delivered items cannot be revoked.

```powershell
$paused = Invoke-StudioApproval @{op='status'; action=$action}
Invoke-StudioApproval @{
    op='restore'; action=$action; expected_version=$paused.version
    target_version=0; reason='Return to simulation before another trial'
}
```

### When manual review resumes

Only the owner changes a queue's mode. Expiry, an exhausted limit or a refusal never raises or lowers it. The queue stops delivering and stays in its mode until the owner acts, and the other queue carries on.

| Situation | What happens | How to continue |
| --- | --- | --- |
| Another workflow is proposed in `conditional` | The request waits for approval. | Approve or deny it. |
| The delivery limit is spent | New proposals, approvals and deliveries are refused. | Configure `assisted` to review by hand. |
| The configuration expired | The same requests are refused. | Configure `assisted`, or the current mode again if the outcomes still support it. |
| The owner paused the queue | Proposals, approvals, deliveries and configuration are refused. | Restore an unexpired `assisted` version, or version zero if none remains. |
| The run was revised | That request is refused. | Revoke it, then propose the run again once it is complete. |
| The workflow, a policy or stored artifact bytes changed | Every request for that run is refused. | Revoke it, then complete and propose a new managed run. |
| Saving a delivery was interrupted | The inbox holds the whole item or nothing. | Repeat the same `deliver` call. It adds the item once and spends one delivery. |

Configuring or restoring makes earlier requests obsolete. Revoke each one that has not been delivered, then propose its run again. A new configuration also starts a new delivery limit, so treat it as a fresh decision.

## Verification and limits

The **Approval expiry** check tries the same assisted approval and delivery one second before expiry and at the exact deadline. Each must succeed before the deadline. At the deadline both must be refused with the inbox, remaining delivery quota and journal unchanged.

Run `python -B -m pipeline.action_checks` for synthetic checks. The default dashboard reports the results in Evals. The controls use no operator profile, real workflow or private request history. Tests also exercise the local adapter with disposable credentials and managed workflow data. They count effects in a synthetic sink that reads both inboxes. Denied, revoked, revised, expired, paused and obsolete requests produce none, and an interrupted delivery produces one after a retry.

The private ledger under the operator profile is scoped to the harness checkout, organization and project. Protect the profile, workflow data and backups. The local lock and atomic replacement cover only the private inbox. External actions would need their own authorization boundary, destination-specific confirmation, delivery reconciliation and independent readback. See [workflow recovery](./workflow-v2.md#recover-an-interrupted-run).
