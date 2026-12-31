# Provisioning managed feature delivery evidence

Managed feature delivery requires an isolated patch application and three independent observations. The test gate requires the actual exit code from a trusted execution environment. The review and security review gates require decisions from separate responsible reviewers. Each gate also requires a typed worker verdict for the exact predecessor inputs.

## Local operator setup

Use the existing local organization rollout in `~/.reality-rode/workflow-access.json`. In the organization's rollout record, configure the three trusted issuer IDs alongside the existing operator credential and organization settings.

```json
{
  "trusted_check_issuers": {
    "trusted-test": "isolated-ci",
    "trusted-review": "code-owner",
    "trusted-security": "security-owner"
  }
}
```

Assign each issuer to an independently controlled source whose results the local operator can authenticate. Configure the issuers before starting the run because a configuration change revokes affected active runs. This deployment uses the operator as the trust boundary for importing results. The organization and repository determine a private namespace under `~/.reality-rode/workflow-authority`. Keep the profile, rollout file and authority directory writable only by the local operator account. On Windows use the profile's private access control list. On Unix the evidence directory and files require owner-only permissions. Workers should receive only their assignment and the authorized result ingress. The local operator uses the existing short-lived `RR_WORKFLOW_OPERATOR_TOKEN` for the evidence commands.

## Applying and checking a candidate

At run creation the broker pins the target repository's committed HEAD. On a `patch-v1` submission it applies validated file operations to a separate workspace inside the organization authority. The accepted patch receipt records the baseline commit, application digest and changed paths. The operator obtains the verified candidate workspace paths and the complete binding at each gate.

```powershell
python -B -m pipeline.workflow_checks challenge --org default --run <run-id>
```

The binding identifies the organization, repository, run, workflow revision, candidate application receipts and immediate gate inputs. Use the workspace path to prepare an isolated snapshot for the named verifier. Keep the broker workspace intact. For tests, use a trusted harness outside the workflow controller and isolate candidate execution from the operator profile and credentials. Capture its actual exit status and hash the resulting report. For code and security review, record the independent reviewer's decision and hash the review record. Use exit code `0` for a human approval and `1` for a human rejection.

Prepare an evidence JSON record with these fields. Use the `binding`, `issuer` and `kind` returned by `challenge`. Set `source_digest` to `sha256:` followed by the lowercase SHA-256 digest of the originating report or decision.

| Field | Value |
| --- | --- |
| `version` | `1` |
| `binding` | The complete binding object from `challenge` |
| `issuer` | The configured issuer from `challenge` |
| `kind` | `test-execution`, `code-review` or `security-review` as supplied by `challenge` |
| `observed_result` | `pass` for exit code zero or `fail` for a nonzero exit code |
| `exit_code` | The observed integer exit code or the human decision code |
| `source_digest` | Digest of the originating evidence |

```powershell
Get-Content -Raw -LiteralPath .\observation.json |
  python -B -m pipeline.workflow_checks attest --org default --run <run-id>
```

The operator host verifies the candidate again before sealing the observation. Identical repeats are idempotent. A correction creates a new revision or downstream input and requires fresh evidence. A gate rejection requires the current independent failure and cites its check ID and observation digest. A live gate waits for independent evidence before opening a provider turn, so that waiting consumes no live attempt. Both CLI and Studio dispatch use the same authorization and evidence checks.

An explicit CLI dispatch or transport retry with `--provider codex-local` runs the synthetic isolation probe on the same connection used for the assigned turn. The actual task proceeds after a successful probe. The controller validates the size of the serialized prompt and its wire frame before claiming live delivery.

## Review gates in other workflows

A step in any other managed workflow becomes a review gate when it requires `trusted-test`, `trusted-review` or `trusted-security`. The [collaborative studio example](../../templates/game-dev-studio/previews/game-delivery-collaborative.md) uses one for replay, code review and security review. The same issuers, commands and evidence record apply, with these differences.

- The binding lists the accepted work from every earlier step that is not itself a gate, with its step ID and digest. Rework changes the binding, so earlier evidence no longer fits.
- `challenge` returns work that is not a patch in `candidate_documents`, because it has no workspace to open. Give the reviewer that exact text.
- The worker submits the same typed verdict, using the step's own output contract as `kind`.
- The workflow preview refuses a gate on the first step, a gate that requires two independent checks and a gate that produces a patch.

A message never counts as evidence, and a gate rejection still needs a failed observation. Messages stop when the run's team no longer has the workflow. Work already assigned can still finish.
