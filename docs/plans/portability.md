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

For the next trial, obtain permission to use another team's original scene. Pin its source revision, expected behavior and independent replay evidence before starting. Repeat on a separately owned non-code test project with synthetic records and a read-only verifier. Keep the same approval, refusal, restart and duplicate-delivery checks. Compare effects and review decisions separately. Keep any service integration disabled until its receiver can resolve uncertain delivery safely and the operator has reviewed its permissions.
