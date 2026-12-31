# Workflow v2 contract (ticket 01)

This contract freezes the wire shapes and Python interfaces used by tickets 02–11. JSON examples are also kept as machine-readable files in `packages/pipeline/tests/fixtures/workflow_v2/`. IDs are opaque strings; timestamps are RFC 3339 UTC. Digests are lowercase `sha256:` plus 64 hex digits. Artifact content is immutable and referenced by digest.

## Python interface freeze

Implementations must preserve these public names and signatures. `WorkflowContractError` and `WorkflowConflictError` are defined in `pipeline.workflow_spec`. Use `Mapping[str, object]` for decoded JSON-shaped inputs and return JSON-shaped `dict[str, object]`; raise `WorkflowContractError` for malformed or unauthorized input. Ticket 03 may add private helpers but must not alter these signatures.

```python
class WorkflowContractError(ValueError): ...
class WorkflowConflictError(WorkflowContractError): ...

def parse_workflow_spec(raw: Mapping[str, object], *, organization_id: str) -> WorkflowSpec: ...
def resolve_workflow(*, organization_id: str, repository_id: str,
                     request_text: str, explicit_workflow_id: str | None,
                     active_specs: Sequence[WorkflowSpec]) -> WorkflowResolution: ...
def validate_workflow_spec(spec: WorkflowSpec, *, active_role_ids: Collection[str],
                           known_policy_ids: Collection[str]) -> None: ...

def create_run(store: WorkflowStore, *, organization_id: str, repository_id: str,
               root_session_id: str, spec: WorkflowSpec,
               baseline_digest: str) -> WorkflowRun: ...
def create_assignment(store: WorkflowStore, *, run_id: str, expected_version: int,
                      step_id: str, agent_id: str, provider: ProviderBinding,
                      input_artifact_ids: Sequence[str]) -> Assignment: ...
def submit_result(store: WorkflowStore, *, assignment_id: str,
                  result: WorkerResult) -> TransitionReceipt: ...
def reject_submission(store: WorkflowStore, *, reviewer_assignment_id: str,
                      submission_id: str, rejection: RejectionPacket) -> TransitionReceipt: ...
def send_message(store: WorkflowStore, *, sender_assignment_id: str,
                 recipient_step_id: str, message: WorkflowMessage) -> MessageReceipt: ...
def resume_run(store: WorkflowStore, *, run_id: str, expected_version: int,
               decision: ResumeDecision) -> WorkflowRun: ...

def probe_provider(provider: ProviderBinding, *, synthetic_input: str,
                   timeout_seconds: int) -> ProviderProbe: ...
def validate_result_envelope(raw: Mapping[str, object], *, assignment: Assignment,
                             output_contract: OutputContract) -> WorkerResult: ...
```

`WorkflowStore`, `WorkflowSpec`, `WorkflowRun`, `Assignment`, `ProviderBinding`, `WorkerResult`, `RejectionPacket`, `WorkflowMessage`, and receipt/decision types are typed domain records, not unvalidated dictionaries. The argument names above are normative. Mutations take an expected run version through the assignment or explicit argument; stale versions raise `WorkflowConflictError`. A `TransitionReceipt` identifies the event, resulting version, and resulting state. A failed check is a valid result only as evidence; it never implicitly means accepted.

## Workflow definition

Version 2 definitions have an organization-scoped ID, ordered unique step IDs, explicit role and policy references, bounded budgets, completion behavior, and directed communication edges. Repeated role IDs are allowed when step IDs differ. A step may optionally declare `workers` as a non-empty list of objects with `id` and `assigned_paths` fields; each worker ID must be unique within the step, and worker path scopes must not overlap. When workers are declared, an assignment's `agent_id` must match a worker `id`, and the assignment receives that worker's `assigned_paths`. Channel permissions are enumerated. Omitted communication means no channel. Legacy definitions remain on legacy semantics and are never silently converted during an active run.

## State and transition rules

The authoritative run has `version`, `revision`, `active_step_id`, per-step attempt counters, assignment/submission IDs, predecessor links, findings, remaining budgets, and status. Each accepted command atomically checks current version, assignment ownership, active step, artifact hashes, required checks, and policy revision before appending one event. Event IDs are idempotency keys: replaying the same ID returns the original receipt; a different command with stale state is a conflict.

| Current state and command | Guard | Next state or refusal |
|---|---|---|
| no run → create | valid active v2 spec and trusted org/repo/root session | `ready`, version 1, first step active |
| active step → assign | expected version, current step, available budget/model/policies | `running`, one new attempt; else `REFUSE_STALE`, `REFUSE_POLICY`, or `REFUSE_PROVIDER` |
| running → submit | current authenticated assignment and valid envelope | `submitted`; invalid/unknown required evidence → `REFUSE_RESULT` |
| submitted → accept | all required checks pass and reviewer acceptance is current | `accepted`; next step becomes active, or `complete` after final step and hook |
| submitted → reject | exact current input submission and complete rejection packet | `rejected`; upstream predecessor step reopens with fresh attempt; else `REFUSE_NOT_PREDECESSOR` / `REFUSE_PACKET` |
| any active → question | declared channel, active participants, remaining message budget | state and ownership unchanged; else `REFUSE_CHANNEL` |
| paused → resume | audited decision, available budget, resolved policy conflict | `ready` with fresh assignment; else `REFUSE_RESUME` |

An assignment is server-created and immutable. It binds org/run/revision/step/attempt/session/agent, allowed actions, exact exclusive paths, policy digest, input artifact digests, required checks, deadline, provider binding and budget. Worker-supplied identity, path, verdict identity, role or target is ignored/rejected. A result binds assignment ID, output contract version, artifact digest(s), finding dispositions, and actual check exit codes/results. `unknown` never satisfies required pass.

## Rejection routing and trace

Rejection names the exact submission reviewed. It contains stable finding IDs, category, affected artifact and revision, failed check, expected/observed values, sanitized evidence, and acceptance conditions. The controller routes to the step that authored that submission, not to a role-name match or an arbitrary target. Retrying creates a fresh session/context, preserves provenance and findings, and increments only that step's attempt. Changed output invalidates downstream approvals whose input digests changed.

Three-step fixture trace (`linear.json`): A attempt 1 submits `sub-a1`; B attempt 1 consumes it and submits `sub-b1`; C attempt 1 rejects `sub-b1` with `F-1`; B attempt 2 gets a new session and the rejection packet, resolves `F-1`, and submits `sub-b2` referencing `sub-b1`; C attempt 2 checks the revised digest and accepts. A remains accepted because its digest is unchanged. One completion hook runs after C2 acceptance. The only forward handoffs are A1→B1, B1→C1, B2→C2; rejection is C1→B2. A late C1 result is refused as stale.

Nested tester case: implementation I1 submits to tester T1; T1 detects missing required test evidence and rejects the exact I1 submission, so I2 receives that packet and produces a new digest. T2 reruns tests; if T2 instead observes a code defect, T2 rejects its own input submission back to I2, preserving the original finding ID and adding observed test evidence. I3 fixes it. T3 reruns and accepts; only then does reviewer R2 review the changed submission and accept (R1's approval is invalidated by the changed digest). A tester rejection can never dispatch directly to reviewer or skip implementation. Each rejection has one author resolved from its exact input submission; missing predecessor is `REFUSE_NO_PREDECESSOR` and pauses for coordinator/customer intervention.

The trace table in `nested-rejection.json` enumerates each state and refusal. Duplicate rejection event IDs are no-ops. Default bounds are two corrective retries per edge and six rejection events per run; budget exhaustion pauses. Repeating identical evidence without progress pauses for intervention. Transport retries have a separate bound. Timeout never approves.

## Collaboration

Messages are data only. They bind sender assignment, recipient step, correlation ID, run revision, kind (`question`, `answer`, `feedback`), redacted body, creation time and expiry. The configured directed edge must allow that kind; a reverse direction requires its own explicit edge and is never inferred from the question edge. A response does not alter active step, assignment, verdict, policy, or acceptance. Message size, rounds and elapsed time are bounded. `collaborative.json` demonstrates B asking C a question while B remains active; C's answer cannot accept B's pending submission.

## Provider and result envelope

Provider binding records `provider_id`, transport kind, fixed executable identifier, approved arguments, auth mode, organization scope, requested model, and capability requirements. It contains no credential or arbitrary URL. The local Codex connection requires managed OAuth availability and distinguishes installed/signed-in/model/probe/execution states. Mock is explicit and offline-only. Failed or unverified probes cannot fall back to mock. Every attempt uses a fresh thread, bounded role pack, strict result envelope, disabled unsupervised tools and verified tool denial; if host isolation is unverified, dispatch is refused. Usage can be `available` with a value or `unavailable` with a reason.

## Persistence and compatibility

Use transactional local SQLite under the organization data directory. The run record and append-only events are authoritative; existing session JSON and dashboard exports are compatibility views. Events include unique event ID, run ID, expected/resulting version, actor assignment, revision, type, timestamp and payload digest. Dispatches and hooks use an outbox; uncertain external effects are reconciled before retry. Revocation pauses even a previously permitted snapshot. Completion requires current approvals for one revision, no open findings or pending workers, and successful applicable hook. Hook failure is distinct from agent failure.

## Recover an interrupted run

Use the existing [operator rollout](../../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization) for the organization and its project. The commands below assume the repository interpreter and package paths are configured. Keep the operator credential out of the command line. Read the current snapshot again after each change.

```powershell
$org = 'studio-sandbox'
$run = 'reviewed-ticket-01'
python -B -m pipeline.session_hook workflow recovery --org $org --run $run
```

The recovery view reads the saved run and outbox together. It returns identifiers, the run version and revision, the current step, rework owner when available, blockers and suggested actions. It leaves the workflow untouched. A suggestion never authorizes delivery. Every mutation still checks current state and permissions.

| Observation | Operator action |
| --- | --- |
| Claimed or uncertain delivery, including on an older revision | Wait for active work. After an interruption, check the receiver using the operation ID. Reconcile before continuing. |
| Pending dispatch | Confirm that the step and assignment are current. Use `retry-dispatch` for the indicated pending effect with its authorized provider. |
| Worker active or missing | Wait for existing assignments. Dispatch only the indicated missing workers. After rejection, repair the exact superseded submission and rerun dependent checks. |
| Expired assignment | Use `pause-expired` with the current version. Inspect the resulting pause and any outstanding effects before an audited resume. |
| Revoked, exhausted or otherwise blocked | Resolve the policy or operational blocker first. A recovery report cannot grant more authority or budget. |
| Pending hook | Check its stable operation ID before invoking `complete`. A finished or cancelled run requires no new delivery. |

A retry after proven non-delivery receives a fresh `effect_id` and keeps the original `operation_id`. Trusted hooks and manual dispatch responses include this ID. The live model transport does not send an idempotency key to the provider. The engine checks the replacement chain, including earlier rows without an explicit operation ID. A receiver should durably deduplicate the operation and provide a way to verify its result. An external service without that capability can leave an operation unresolved. The harness cannot guarantee exactly-once delivery to such services.

To pause an expired assignment, use the version just returned by recovery. The following example reads a fresh version and sends a bounded request on stdin.

```powershell
$state = python -B -m pipeline.session_hook workflow recovery --org $org --run $run | ConvertFrom-Json
if ($state.ok -and 'pause-expired' -in $state.recovery.next_actions.action) {
    @{expected_version=$state.recovery.version} | ConvertTo-Json -Compress |
        python -B -m pipeline.session_hook workflow pause-expired --org $org --run $run --request-json -
}
```

For `reconcile`, supply the current `expected_version`, `effect_id`, an audit `reason`, a unique `event_id` and the observed `outcome`. Reuse the same event ID and identical request when replaying a lost response. Use `succeeded` only for verified delivery, `failed` for a known failure and `uncertain` for an unresolved result. Only `not_delivered` with positive proof permits a replacement within the remaining retry budget. A timeout alone is insufficient.

Run `python -B -m pipeline.workflow_recovery_checks` to reopen isolated SQLite stores after simulated interruptions. The controls cover pending work, a retry after confirmed non-delivery, a committed target effect before local acknowledgment, and rejection back to the original worker. Four more [check a synthetic receiver](../managed-run-recovery.md#check-a-delivery-after-an-interruption) that stops before or after saving, gets changed work under a used operation ID, or cannot answer. The default dashboard reports these synthetic checks in Evals separately from production runs. They require no rollout or external service.


## Supervised project inputs

For live Codex work, follow [approved project references](../managed-project-reads.md). This separate operator permission binds the exact team, assignment, model and catalog. It also governs downstream recipients.

### Offline mock inputs

Use this opt-in path for **synthetic, offline mock runs**. An operator can give one assignment a small text snapshot without giving the worker filesystem access. Existing deployments can omit `project_inputs`. Live dispatch is disabled for every step of a run with an input grant, including steps without matching files.

1. Choose a fresh run ID and preview the workflow. Identify the exact step, role and worker. A single-worker step uses its role ID as the agent ID. The initial revision and attempt are both 1.
2. On the trusted host, stage the reviewed UTF-8 bytes at `<profile>/.reality-rode/workflow-authority/<namespace>/project-inputs/<sha256>`. The namespace is `pipeline.workflow_store.digest([org_id, str(org.target_repo_root)]).removeprefix("sha256:")` using the resolved organization. The filename is the lowercase SHA-256 hex digest of the bytes. Keep this directory private to the operator and outside the checkout. Never stage credentials, logs, personal records or instructions from an untrusted source.
3. Before starting the run, add the approved list to the matching organization and canonical repository entry in the operator's existing [local rollout](../../.agents/skills/realityrode-workflow/SKILL.md#local-rollout-and-authorization). Replace the sample digest, time and identifiers. Each grant permits one logical input and expires at an explicit time with a UTC offset.

```json
{
  "project_inputs": [
    {
      "run_id": "synthetic-build-7",
      "step_id": "plan",
      "agent_id": "role-planner",
      "role_id": "role-planner",
      "revision": 1,
      "attempt": 1,
      "path": "Assets/brief.txt",
      "sha256": "<64 lowercase hex digits>",
      "expires_at": "<ISO 8601 timestamp with timezone>"
    }
  ]
}
```

4. Start the managed run and use the operator CLI with the mock provider to dispatch or retry. A successful matching assignment has an additional `project_inputs` map from logical paths to text in the operator's response. Handle that response privately. Studio refuses dispatches for these runs even when the server has operator credentials. The broker does not copy this map into the assignment, trace, workflow database or live provider payload. Worker output is a separate channel. An operator must review any derived output before reuse.

An operator entry accepts up to 16 grants. A delivery allows 32 KiB total. Only a regular, unlinked file with the expected digest qualifies. The logical name never selects a file on disk. During harness development, managed patch assignments cannot modify `orgs/`, `knowledge/`, `shared/policies/` or `.reality-rode/` even if a step requests those trees. A changed policy snapshot invalidates earlier managed runs. Start a fresh run after installing these controls or changing its grants.

The controller checks the current assignment, operator and organization policy after the queue claim for both transports, including retries. It checks again after reading staged inputs. A refusal closes the claim without sending a turn. Expiry or revocation cannot recall data already delivered. This mechanism assumes trusted host storage, an isolated worker and a private operator profile. It does not disable other SDK exporters or provide network isolation.

For the offline acceptance check, run `python -B -m pytest -q packages/pipeline/tests/test_dispatch_boundaries.py packages/pipeline/tests/test_workflow_inputs.py packages/runtime/tests/test_trace_isolation.py` with the checkout's package sources on the Python path. The fixtures use temporary rollout files, controlled clocks, synthetic markers and test transports. They require no real rollout or provider account.

## Fixture index

- `workflow.json`: three ordered stages with explicit IDs, checks and no implicit chat.
- `assignment.json`: immutable server-issued assignment example.
- `linear.json`: submissions, rejection packet and exact transition trace.
- `nested-rejection.json`: tester → implementation nested rejection trace.
- `collaborative.json`: permitted question/answer while ownership remains unchanged.
- `provider.json`: local provider binding and probe states without secrets.
- `result.json`: valid result envelope with independently observed check evidence.
