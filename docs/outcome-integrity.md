# Independent outcome verification

Use this procedure for new supervised jobs. It supersedes the unsigned snapshot example in [Record a supervised job](metrics.md#record-a-supervised-job). Existing well-formed intake remains in the denominator. Unsigned rows, missing keys and worker claims cannot establish an effect or approval. Leave old files intact. Use fresh job and run IDs for retries.

## Who can write

| Writer | Record | What it establishes |
| --- | --- | --- |
| Intake operator (`intake`) | `Job` in `production/intake.jsonl` | Before dispatch, bind the organization, job, exact session turn ID, operation, immutable revision, SHA-256 of the exact input bytes, worker, verifier and owner. Set approval requirements and any prespecified evaluation score here. |
| Session recorder | `role-runs.jsonl` | Policy result and worker declaration for that turn. Worker-supplied verification and approval fields have no authority. |
| Assigned independent reader (`verifier_id`) | `Evidence` in `production/evidence.jsonl` | Check the actual effect against the assignment. Confirm a write for this attempt and read the result back. Report `passed`, `failed` or `unverified`. |
| Assigned owner (`owner_id`) | `Decision` in `production/decisions.jsonl` | Accept or reject the exact assignment separately from the technical check. A verified job grants no permission to publish. |

Use four distinct principals. Give each of the three receipt writers its own random 32-byte key per organization and checkout. Give the worker none. Keep the trusted map of writer IDs to keys outside the project, worker environment and evidence files. The exporter needs all verification keys and can therefore create receipts. Protect it as a trusted operator. HMAC-SHA256 covers the receipt type and normalized fields. Changing a label or substituting another writer's key invalidates the receipt.

Use `append_receipt` with each writer's own identity and key. It opens the destination for append only. Serialize writers and export a stable snapshot. One receipt per job and run per file is allowed. Even identical duplicates invalidate that label. Ambiguous intake or run IDs block credit. A malformed line can hide a duplicate, so malformed intake or run files suspend authentication and malformed observation or decision files withhold the affected labels. Inspect `invalid_rows` before interpreting totals.

## Reproduce locally

From the checkout root with package sources on the Python path, run

```sh
python -B -m pytest -q --import-mode=importlib packages/harness/tests/test_trial_evidence.py packages/pipeline/tests/test_outcomes.py
```

The [mixed export test](../packages/pipeline/tests/test_outcomes.py) runs the CLI against a temporary store. Seven jobs yield one verified, one failed, four pending and one missing. Two effects supply labels. One of the two declared successes silently failed. Check `metrics.json` under `job_outcomes` and `silent_failure_rate`. History carries totals only. Explicitly unverified effects stay out of label coverage, correlation pairs and silent-failure samples. A confirmed policy failure still fails a job.

This single-process example simulates separate writers with disposable keys. Real readers must independently check the input digest and revision and observe the result before sealing a receipt.

```python
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes
from tempfile import TemporaryDirectory

from pipeline.export_ui import export_ui
from pipeline.outcomes import Decision, Evidence, Job, append_receipt

with TemporaryDirectory() as tmp:
    data = Path(tmp) / "data"
    keys = {who: token_bytes(32) for who in ("intake", "reader", "owner")}
    binding = dict(org_id="default", job_id="job-1", run_id="run-build-1",
                   operation_id="build", revision="rev-b", worker_id="builder",
                   input_sha256=sha256(b"build input").hexdigest(),
                   verifier_id="reader", owner_id="owner")
    append_receipt(data, Job(**binding, approval_required=True),
                   writer_id="intake", key=keys["intake"])
    (data / "role-runs.jsonl").write_text(
        '{"id":"run-build-1","compliant":true,"outcome":"passed"}\n', encoding="utf-8")
    append_receipt(data, Evidence(**binding, effect="unverified"),
                   writer_id="reader", key=keys["reader"])
    append_receipt(data, Decision(**binding, approval="rejected"),
                   writer_id="owner", key=keys["owner"])
    result = export_ui(Path(tmp) / "report", data_dir=data, outcome_keys=keys)
    assert result["metrics"]["job_outcomes"]["pending"] == 1
```

For the CLI, have a trusted key provider pipe a single JSON object into `python -B -m pipeline.export_ui --org default --outcome-keys-stdin --out results/outcome-check`. The only top-level key must be the selected organization ID. Its value maps writer IDs to hex-encoded 32-byte keys. Never put key material in arguments or logs. Without this option the ordinary export still runs the four synthetic controls and grants no authenticated credit.

In `evals.json`, select `agent_id == "outcome-integrity"`. The control's `passed` reports whether the check caught the expected behavior. Its `verification` reports the effect. A fresh write passes, a no-op fails, and stale and missing attempts are unverified. The stale control also checks duplicate and wrong-key receipts. Harness JSONL includes the run ID and verification independently of schema and judge results. Backing stores must acknowledge completed writes with `True`. An unavailable acknowledgment or unreadable store leaves verification unknown.

## Remaining trust boundary

The operator must authenticate principals, prevent aliases, protect the recorder, keys and files, and enforce fresh IDs. A valid receipt authenticates the writer's statement. It cannot prove an honest observation, detect deletion or rollback of a complete history, or isolate hostile Python running in the verifier process. The harness is a cooperative test fixture. Use separate OS identities and protected storage before unattended use. Keep raw inputs, receipts and keys private.
