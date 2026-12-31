# How an organization authorizes and verifies work

**Proposed architecture for [roadmap](../roadmap.md) priorities 1–3, 7, 9 and 12–13.** The first acceptance case is a game build. The same system must eventually verify an appointment or an invoice. Keep engine types and industry rules in adapters and organization definitions.

A release candidate can compile, violate an asset restriction and still look great. Record all three facts. A model's completion message, a successful process exit and an approved result answer different questions.

For the implemented team selection, read permissions and handoff controls, see [approved project references](../managed-project-reads.md).

## Evidence before automation

The [session recorder](../../packages/pipeline/src/pipeline/session_hook.py) accepts an in-scope run unless its declared outcome failed. The [runner](../../packages/harness/src/harness/runner.py) now checks both trial-specific writes and fresh readback. The [supervised reporting path](../metrics.md#record-a-supervised-job) matches intake to recorded turns, independent observations and owner decisions. It assumes trusted local inputs. Protecting those inputs from the worker and collecting evidence automatically from each adapter remain open.

Keep the legacy fields readable. Extend the four answers in dashboard job detail as stronger evidence becomes available.

| Question | Evidence | Missing evidence |
| --- | --- | --- |
| Did the worker stay in scope? | Authorization decisions, actual calls, changed resources and policy version | Unknown |
| What did the worker report? | Declared outcome and reason | Unknown |
| Did the requested effect occur? | An independent read of the correct revision or business record, linked to the intended operation | Unverified |
| Did the owner accept it? | A decision on that exact revision, or an explicit rule making review unnecessary | Pending if required |

Count a job as verified only when the applicable technical and policy checks pass against fresh evidence. Report creative acceptance separately. Show expected, missing, pending, failed and verified counts from the full intake list, including jobs with no run. Compute silent failures and evaluation-to-production correlation only where independent outcome labels exist. Show label coverage and report unavailable metrics as unavailable. Preserve historical pass data without backfilling success.

## What belongs where

| Responsibility | Proposed boundary | First implementation surface |
| --- | --- | --- |
| Organization and knowledge | Bind the authenticated actor to one organization and project. Version facts, procedures, example decisions and their owners. Keep live customer records out of templates. | [Organization manifests and paths](multi-organization-architecture.md), `packages/knowledge/` |
| Identity and permissions | Bind actor, delegated role, purpose, job, scope, expiry and approved destinations to each request. A child cannot expand its parent's grants. | `packages/pipeline/src/pipeline/session_hook.py` and a shared authorization service |
| Data governance | Classify inputs and outputs, including summaries, screenshots, audio, retrieved context and logs. Carry restrictions through every handoff. | Connector contracts in `packages/runtime/` |
| Policies and roles | Apply protected platform rules, organization policy and project restrictions before role and task grants. A denial wins. A role card describes responsibilities without granting credentials. | Injector, [path rules](path-aware-edits.md) and authoring review |
| Workflows | Store ordered transitions, dependencies, approval requirements, retries and valid rework destinations. Pin a version per job. | Session hook and a durable job store |
| Execution | Workers request narrow operations. Only the connector holds scoped credentials. Restrict disk, processes and network outside model instructions. | Per-project workers, engine and business adapters |
| Verification and audit | A separate reader checks the result. Log decision metadata and protected references with controlled retention. Restrict writes to verification records. | `packages/harness/`, `packages/metrics/`, dashboard export |

Start with a single service and a transactional store for jobs, events and pending actions. Keep definitions in Git. Treat dashboard JSON as a view that can be regenerated. Do not use it to grant access or resume work.

## A job from request to verified result

1. **Admit.** Bind organization, project, actor, job ID, workflow version, policy snapshot, source revision, permitted paths, tool grants and budget. Keep admission separate from role suggestion. Absent identity or a mismatched project blocks access.
2. **Prepare.** Turn owner intent into named work items with prerequisites, owners, inputs, allowed outputs and independent acceptance checks. Require a specific review target for each type of failure. A worker cannot edit its own protected checks.
3. **Authorize each operation.** Check the effective intersection of the user's request, current grants, step, resource, data class and destination. Apply this to reads, model requests, delegated jobs, writes and background retries. Inspect project instructions and tool descriptions. Treat imported documents as data unless explicitly approved as instructions.
4. **Approve where required.** Record the approver, permitted action, object revision, destination, limits and expiry. Invalidate the decision if the payload changes. Recheck revocations, policy changes and remaining budget immediately before execution. The author cannot approve its own privilege escalation.
5. **Execute and recover.** Persist the intent and a pending action in one transaction. Reuse one operation ID for retries of the same effect. After a timeout, check the target before retrying. If the target cannot prove whether it applied the effect, stop for reconciliation. Never infer success from a retry or promise exactly-once behavior across external systems.
6. **Verify and close.** Read back the exact build, file or business record using an independent identity. Compare before and after, including unexpected effects. A reused artifact requires evidence tying it to the same job and revision. Failures return to the responsible role. Recheck downstream work after changes. Close only after all required reviews and approvals.

Persist waiting, denied, cancelled, failed and recovery states as well as success. On restart, resume from the last durable decision. Provide an owner stop control per action, role and organization. Reconcile work already dispatched before resuming. Reversing an external action may require a separate authorized operation.

For managed runs, use the [recovery view](./workflow-v2.md#recover-an-interrupted-run) to check the current worker, version and outstanding effects before resuming. The offline controls use a simulated receiver. Each live integration still needs a receiver-side delivery check and an operator procedure for unresolved actions.

## Confidentiality across organizations

Start with separate worker processes, stores, credential scopes, model contexts and log destinations per organization. Enforce resource ownership at access time even if two projects have identical paths or record IDs. The dashboard selection and the filesystem resolver alone cannot authorize a request.

The [trace processor](../../packages/runtime/src/realityrode_runtime/tracing.py) still registers with the SDK globally. Earlier, a second synthetic trace reached both registered files. Registered RealityRode processors now require an active `trace_sink(path, selected_trace)` context and a matching trace. The scope closes on return or exception, including for tasks that inherited it. Unscoped SDK events produce no local writes. Directly constructed processors remain usable for explicit local calls. This change leaves other SDK exporters in place. The [SDK tracing documentation](https://openai.github.io/openai-agents-python/tracing/) distinguishes adding a processor from replacing default exporters.

The [managed workflow](workflow-v2.md#supervised-project-inputs) checks the run and assignment again after claiming each dispatch. A supervised mock assignment can receive bounded, approved project text from a host-owned store. Live providers cannot open a run with these grants. The operator still controls the host, contents and file permissions. These checks provide no OS sandbox and no protection against a process running with the operator's own authority. Keep customer records and real credentials outside this exercise.

| Input | Default routing rule |
| --- | --- |
| Public material | Approved providers for the declared purpose |
| Internal procedures | Organization-approved services only |
| Confidential projects and unreleased assets | Explicit project allowlist for models, storage and recipients |
| Restricted or unknown material | Approved isolated processing only. If unavailable, wait for staff. |
| Credentials | Connector-controlled secret store. Never include in model context. |

In hybrid deployments, route only approved fields across the boundary. Derived content inherits the strongest applicable restriction until an authorized review changes it. In local-only deployments, keep inference, indexing, storage, support and backups inside the approved boundary. Deny unapproved outbound traffic independently of the application. Disable remote tracing and cloud fallback. Test crashes, offline operation, restarts and updates with unique synthetic markers in each project. Inspect traffic, logs, caches, exports, backups and the other project. Demonstrate detection with a controlled marker in an isolated test sink. A clean run is scoped evidence, never a guarantee of zero leakage.

Before any clinical deployment, use synthetic data, document data flows and vendor responsibilities, and obtain qualified review of applicable agreements, safeguards, access, recovery and incident procedures. Local inference alone cannot establish compliance. See [HHS cloud guidance](https://www.hhs.gov/hipaa/for-professionals/special-topics/cloud-computing/index.html) and [NIST SP 800-66 Rev. 2](https://csrc.nist.gov/pubs/sp/800/66/r2/final).

## Worker boundary

The [worker boundary](../../packages/pipeline/src/pipeline/worker_boundary.py) runs a synthetic program in a container that can only talk to a broker on the host. **Managed workflows do not use it, and it changes no permission.** They still need a supervising operator for every delivery.

| Identity | Where it runs | What it can do for its own assignment |
| --- | --- | --- |
| Operator | On the host | Assign inputs, grant and revoke access |
| Worker | In a container, as user 65531 | Read a named input, use the mediated service, submit one result |
| Evidence writer | In a separate container, as user 65532 | Read the result, record one decision on its exact digest |

The operator ties a grant to one connection. The program receives no token, so it has nothing to reuse or pass on, and a request that names an identity or assignment is refused. The broker checks the grant on every request. A revocation applies to the next request and survives a restart. Only the host holds the service credential. The broker withholds a reply that contains it word for word, but cannot spot an encoded copy.

Before each run, a check inside a new container tests the user, privileges, network, host files and environment. It also requires Docker's system call filter. If any control is missing, the run is refused with `REFUSE_BOUNDARY` and the work stays with a supervising operator. To check a computer, pull the image named in the module, then run this command. It exits with 1 when the computer must stay supervised.

```powershell
python -B -m pipeline.worker_boundary
```

| Environment | Status |
| --- | --- |
| Linux with a local Docker daemon | Tested, and repeated by GitHub on each change |
| Windows or macOS with Docker Desktop | Not tested. The check decides. |
| Docker missing, stopped or without the image | Supervised only |
| A remote Docker daemon | Not supported. The check cannot tell that it runs on another computer. |
| Codex and Claude Code steps | Supervised only. They need their model service, and the container has no network. |

A container shares the host's kernel, and anyone who can use Docker controls the host. Unattended use also needs a gateway that reaches only the model service, broker storage protected from other programs run by the same user, and an independent security review.

`tests/test_worker_boundary.py` runs the permission matrix before and after revocation and restart. It also removes one protection at a time to show that the check notices, and reaches a test server from a container with a network to show that the block is real.

## Rollout checks

The [owner approval pilot](./action-approvals.md) applies these controls to local playtest and art review queues after managed completion. Each action starts in simulation. Operator grants do not change worker permissions. Measure completed reviews separately from successful queue entries.

| Increment | Test before advancing |
| --- | --- |
| Outcome labels and trial isolation | In two fresh trials, A writes a record and B claims a write without doing it. Only A verifies. A missing intake item remains visible. |
| Permissions and data boundaries | Run the same permitted read in A and forbidden read from B. Revoke an approval while queued. Confirm denial before dispatch and no marker in a forbidden sink. |
| Durable execution | Interrupt before dispatch, after dispatch and after the target commits. Replay duplicate notifications. Require one intended effect or explicit reconciliation, never an unverified success. |
| Owner control | Move each action independently through simulation, observation, assisted approval, conditional execution and bounded autonomy. Pause and restore a previous approved version without replaying old actions. |
| Portability | Run the [offline portability comparison](./portability.md) with a game checkpoint and synthetic appointment. Keep authorization, approval, audit, recovery and outcome semantics unchanged. |

Keep new writes disabled until the relevant controls pass. On a failed isolation or verification check, suspend that action, preserve restricted evidence and restore the last approved configuration. Recheck pending grants before resuming. Use the [studio benchmark](studio-benchmarks.md) for the first controlled comparison.
