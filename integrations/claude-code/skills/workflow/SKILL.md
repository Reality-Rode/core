---
name: workflow
description: Preview and operate an explicitly selected RealityRode managed workflow through its shared controller.
---

# RealityRode workflow

In PowerShell, put `& ` in front of the command.

Use the RealityRode controller for workflow discovery and run operations. Do not duplicate role or policy definitions here; the selected workflow and organization catalog are authoritative.

## Local rollout and authorization

The operator enables a managed workflow for an organization and its canonical repository in `~/.reality-rode/workflow-access.json`. The controller resolves the profile from the operating system account. Keep this file private to that account and out of the repository. On POSIX the file must be owned by the operator account with mode `0600`. On Windows restrict its ACL to the operator account.

```json
{
  "version": 1,
  "organizations": [
    {
      "organization_id": "<organization-id>",
      "repository_id": "<absolute canonical repository path>",
      "enabled": true,
      "allow_mock": false,
      "operator_token_sha256": "<lowercase hex SHA-256 digest of the operator credential>",
      "expires_at": "<ISO 8601 timestamp with timezone, within 24 hours>"
    }
  ]
}
```

Set `RR_WORKFLOW_OPERATOR_TOKEN` through the operator's protected environment for the CLI or loopback Studio server. The credential is a randomly generated, 64-character lowercase hex string. CLI preview, start, inspect, dispatch, peer assignment, resume, completion, reconciliation, and dispatch retry require this operator credential. Offline workers use their current assignment ID and session ID for result submission, rejection, or messaging. Pass worker requests via stdin JSON without exposing assignment credentials in logs.

Use the active named organization with `--org <organization-id>`, or use the `default` organization with its own explicit rollout entry. The active organization knowledge must contain the exact versions of `policy-secrets` and `policy-destructive-ops` pinned under `shared/policies` at `1.0.0`, as well as any additional mandatory shared policy versions in the organization manifest. Managed workflow commands use the organization-configured locations and refuse path overrides.

Studio also requires the current loopback authoring session. Codex sign-in and provider probing are separate from operator authorization. Set `allow_mock` to `true` to enable offline mock dispatch and the fixed **Run mock workflow demo** action in Studio. Both runs use disposable data, a mock provider, and synthetic inputs. The linear and collaborative traces show the exact rejected test submission, the corrective attempt, and completion. The collaborative trace adds a question and answer on the declared channels.

## Entry rule

For a feature request, preview the available workflow before work begins. A plain-language request to use a managed workflow and explicit invocation of this skill both use the same preview command and controller as direct CLI use:

```bash
"${user_config.python}" -I -B "${CLAUDE_PLUGIN_ROOT}/realityrode.py" "--checkout=${user_config.checkout}" "--org=${user_config.organization}" session workflow preview --task "<task>" --workflow feature-delivery-v2
```

Review the returned workflow, selection reason, roles, required policies, exclusive paths, communication edges, and plan-only status. If selection is ambiguous, show the returned candidates and wait for the user to choose. Never infer approval from a preview. The v2 definition is opt-in and does not replace the unversioned legacy workflow.

## Start and inspect

After the preview is accepted, start the managed run with a unique root session ID:

```bash
"${user_config.python}" -I -B "${CLAUDE_PLUGIN_ROOT}/realityrode.py" "--checkout=${user_config.checkout}" "--org=${user_config.organization}" session workflow start --run "<root-session-id>" --task "<task>" --workflow feature-delivery-v2
"${user_config.python}" -I -B "${CLAUDE_PLUGIN_ROOT}/realityrode.py" "--checkout=${user_config.checkout}" "--org=${user_config.organization}" session workflow inspect --run "<root-session-id>"
```

Use the same controller operations for dispatch, assignment, result submission, rejection, messaging, resume, and completion. Pass only fields accepted by the CLI contract. Each attempt uses the assignment returned by the controller; never switch roles or edit paths manually to bypass it. In linear mode, a rejection names the exact submission and returns to its author with a fresh attempt. Questions are allowed only on declared edges and never change stage ownership.

Testing, review, and security review in `feature-delivery-v2` require the host's respective `trusted-test`, `trusted-review`, and `trusted-security` check runners. The controller refuses dispatch at a gate whose runner is unavailable. A gate verdict is bound to the assigned revision and input artifact digests.

For requests that do not select v2, preserve the established unversioned admission and handoff behavior. A direct CLI caller faces the same controller checks as a skill caller.
