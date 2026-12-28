# Cross-industry workflow checks

P12 tests whether the same workflow rules still work when the task changes. The first comparison uses a fictional game room and a fictional service calendar. Both run locally in temporary directories. No operator credentials, network connection, model, Unity installation or customer records are needed.

## Reproduce the comparison

From a development checkout with the Python packages installed, run the following command twice.

```sh
python -B -m pipeline.portability_checks
```

Each invocation creates fresh projects and returns six evaluation rows. An exit code of zero means all six checks passed. A nonzero exit code calls for investigation before using the affected adapter. Compare the task IDs, verdicts and fault labels between runs. Run IDs, approval journals and receiver files never enter the report.

The Default dashboard runs the same controls during export. In **Quality checks**, open **Cross-industry checks**. Named organizations and exports using a custom data or knowledge directory skip this group. The results are synthetic evaluations. They do not count as live jobs, worker performance, paid usage or owner acceptance.

## What changes between projects

| Fixture | Requested effect | Proposal that must fail | Independent observation |
| --- | --- | --- | --- |
| Game scene | Put a checkpoint on a walkable tile in Paper Observatory | A checkpoint on a blocked tile | The saved room has one checkpoint at the requested coordinates. |
| Service appointment | Reserve an available slot for a fictional tune-up | A closed slot | The saved schedule contains exactly the requested service and slot. |

Both projects reuse the same logical job ID, workflow ID, roles and relative receiver filename. Each has its own organization, project root, knowledge, workflow database, approval journal and receiver. The worker submits a candidate to the managed controller. The controller checks it, stores the accepted artifact and hands the stored input to a separate review role after reopening the database. Both mock assignments have read and submit permissions. The operator simulation alone handles approval and writes to the fixture.

The approval board starts in simulation and moves through observation to assisted mode. Its offline destinations are separate from the live playtest and art review inboxes. Each request binds the completed run, revision, accepted artifacts, destination and project scope. A simulated operator approves one delivery. A separate journal copy tests revocation so the approved path never restores a revoked request.

## Interpret the six results

- **Placing a game checkpoint** and **Reserving an appointment** require the correct effect in a fresh read of the selected receiver. The expected fixture is defined independently of the writer.
- **Keeping projects separate** checks that a reviewer cannot reject work outside its permissions. It also tests recovery under a different organization or project, approval replay under a different scope and cross-domain readback.
- **Stopping revoked work** exercises delivery while approval is pending, after a revision change and after revocation.
- **Recovering interrupted delivery** checks the next worker after restart, then simulates a lost acknowledgement after commit. Replaying the journal must preserve a single approval, operation ID, inbox entry and receiver effect.
- **Checking independent evidence** uses the outcome reconciler. Missing and stale observations must stay pending even after a reported success. A copy with the correct identifiers and a corrupted effect must fail. The receiver must reject a mismatched revision or operation.

The four shared checks must pass in both domains. An exception or incomplete exercise cannot earn a pass. The harness returns fixed fault descriptions to avoid exposing private paths or payloads. Run the corresponding tests in `packages/pipeline/tests/test_portability_*.py` to isolate failures.

## Evidence still needed

The fixtures are controlled tests of the coordination software. The workers, owner decision and service endpoint are simulated. These checks establish neither independent reviewer identity nor operating-system isolation, real booking delivery or creative quality.

## P12B project trials

A finished game or deployed service is unnecessary. A developer can rehearse one original room where activating a checkpoint changes the next spawn. A non-code team can reserve one fictional slot in a test calendar. Pick one operation that is safe to replay, one forbidden operation and one observable change. Keep an independent read-only way to see both the resulting state and the number of applications.

**What we need from each owner.** Supply a local path or repository link, permission for an isolated test, a source revision and one expected behavior. Identify the person who can review the outcome and how to observe it independently. A non-code team can pin the SHA-256 of a sanitized source export instead of a Git revision. Keep credentials, customer records and private source material out of the harness. Use an alias for each owner and keep it consistent across projects.

### Rehearse one change

Work in a private directory outside the checkout. Use fresh filenames for each attempt. Save a sanitized snapshot as `room.json`. This example is fictional. Replace the revision and observations with the project's actual values before a trial.

```json
{
  "domain": "scene",
  "owner": "team-a",
  "project": "test-room",
  "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "verifier": "spawn-reader",
  "initial": "entrance",
  "request": "activate-checkpoint",
  "refused": "activate-blocked-tile",
  "transitions": {"activate-checkpoint": "checkpoint"},
  "expected": "checkpoint"
}
```

Use `scene` or `non-code`. Use lowercase letters, digits and hyphens for aliases, states and actions, with an alphanumeric first character and a 40-character limit. Use a 40- or 64-character lowercase hexadecimal revision. Export up to 32 allowed transitions for the initial state. State the expected behavior separately before the run. The request must be present and the forbidden action absent. All input files must be ordinary, unlinked UTF-8 JSON files of at most 16 KiB each, with unique fields.

Run from an environment with the harness packages installed. The following examples use PowerShell 7.

```powershell
python -B -m pipeline.independent_trials prepare --project room.json --confirm-permission > room.pin.json
if ($LASTEXITCODE) { throw 'Check the snapshot and controls before replay' }
```

The harness runs the P12A safeguards on the snapshot in a temporary project. It never launches a game, runs an uploaded verifier or connects to a service. On success it prints a private pin with a fresh trial ID, mode and digest of the exact snapshot bytes. Save the pin before replay. Changing the file, even its whitespace, requires a new pin and new evidence.

In the authorized sandbox, have the named read-only verifier capture the starting state. Then apply the operation once and retry the **same** operation using the trial ID as its identity. Have the verifier record the state after each attempt and count actual applications. For a checkpoint, check the next spawn after each attempt and count the committed activations. A final state alone can hide duplicates. Have the owner review the result separately. Save the observation as `room.observed.json` using this shape. Copy the actual trial ID from the pin and use the real reading and decision.

```json
{
  "trial_id": "<trial ID from room.pin.json>",
  "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "verifier": "spawn-reader",
  "before": "entrance",
  "observed": "checkpoint",
  "after_retry": "checkpoint",
  "applications": 1,
  "decision": "pending"
}
```

```powershell
python -B -m pipeline.independent_trials verify --trial room.json room.pin.json room.observed.json
```

The report separates the five local controls, matching observations, single application and owner decision. Only `accepted` with matching effects, one application and all controls passing exits zero. A `pending` or `rejected` decision stays visible even if the change worked. A binding error stops verification. Retain pin and evidence together under the owner's retention policy.

### Compare independent projects

Use another team's original scene and a separately owned non-code project with fictional records. Prepare each with both `--confirm-permission` and `--confirm-independent` **before** replay. Use a new pin for each. A rehearsal cannot enter a comparison. For a calendar, the initial state might be `open`, with request `reserve`, expected state `reserved` and forbidden action `reserve-closed-slot`.

```powershell
python -B -m pipeline.independent_trials compare `
  --scene room.json room.pin.json room.observed.json `
  --non-code calendar.json calendar.pin.json calendar.observed.json
```

Both projects must have different owner and project aliases. The command rechecks the original snapshots and evidence, then reports each result. A trusted operator must confirm ownership, source revision, permission, verifier independence and the owner's decision. A digest binds files to a trial. It cannot authenticate people or prove the provenance of a manually supplied observation. Keep the original replay artifacts for review. A passing local model of the workflow cannot establish live delivery safety.

The Default dashboard's **Trial evidence checks** exercise the matching and independence rules with synthetic inputs only. No project files, private pins or judgments are imported. The two independent trials remain outstanding until their owners supply evidence.
