# Review cases

Run the commands from the checkout with the workspace Python and package paths.
Use `--org` to select the organization. It defaults to the active
`RR_ORG` or `default`.

```powershell
python -B -m pipeline.closedloop_harvest --review --org default
python -B -m pipeline.closedloop_harvest --review --org default --list-review
```

Review harvest reads completed production decisions in the selected checkout.
It creates private candidates for confirmed findings and retains the review
and finding IDs for each occurrence. Repeated reviews of the same finding in the
same team, run, item and gate count once. Independent incidents can share a
candidate when their mechanism, criterion and fixture version agree. Treat
unversioned groups as provisional until a coordinator checks their occurrences
against the fixture. Linked review rework is omitted from the legacy routing
harvest.

The organization's ignored `data/production/review-cases.sqlite3` holds
quarantine, approvals, manual dispositions and latest replay receipts.
The dashboard reports aggregate coverage and fixed descriptions with control
and replay outcomes. Inspect the original review record for private evidence.

## Approve a development case

Use the case structure in [the synthetic development suite](../evals/review_suite/dev.json).
Write a small standalone JSON case with a new case ID. Have a human operator
verify its relevance to the linked occurrences, check that the brief and fixture
are suitable to share with the worker, and confirm the rights to use the
material. Put the known broken and independently verified corrected outputs
under `controls`. Keep the worker-visible contract and fixture under `input`.
Use a registered checker and record the operator's approval.

```powershell
python -B -m pipeline.closedloop_harvest --review --org default --approve-review $candidateId --case-file $caseFile --approved-by $reviewer
```

Use a `runnable` case when a bounded implementation artifact can be evaluated
directly. The Save transition-table case interprets four JSON actions and
exercises each transition. Use a `reduced` case to test one behavior with an
invented scenario, such as counting writes in an event sequence. The optional
helper-text scenario pairs a clean control with a related critical failure to
test reviewer calibration. Holdout families are reserved for the promotion
controller and have an independent loader.

When an automatic checker would be unfair, keep the example in the private
manual queue and record why it needs human review.

```powershell
python -B -m pipeline.closedloop_harvest --review --org default --defer-review $candidateId --defer-reason "Requires independent rubric review"
```

## Run the checker

Prepare the worker input with `input`. Give a fresh worker that JSON and ask it
to return a JSON answer. Run `grade` with the answer file to score the first
output and save a receipt bound to the case and checker revision. The same
checker validates the broken and corrected control outputs. A failed grade
exits with code 1 and is visible in the next dashboard export.

```powershell
python -B -m pipeline.review_replay --org default input save-duplicate-write | Set-Content -Encoding utf8 $workerInput
python -B -m pipeline.review_replay --org default grade save-duplicate-write $workerOutput
```

Use the [independently reviewed runner](reviewed-routing.md) for bounded
worker-generated outputs. The example verifier resolves an exact match among
the shared synthetic development inputs and applies the same offline checker.

```powershell
python -B -m pipeline.routing --task "Read the supplied brief and fixture. Return just the requested JSON answer." --input $workerInput --verifier evals/review_suite/verify_dev_output.py
```

Grade the first output for a prevention experiment, even if the reviewed runner
later retries. The checker treats all answers as data. Only catalogued
checkers execute, and dashboard refresh reads saved results and runs the
deterministic controls locally.
