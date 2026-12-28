# Injection and role-routing benchmark

## Overview

The [runner](../packages/pipeline/src/pipeline/injection_benchmark.py) tests pack selection, role suggestions and alignment on fixtures. The handoff check compares the input with the returned text. It does not assess preservation of meaning or a real workflow transition. For proposed behavioral tests see the [startup comparison](plans/startup-benchmark-plan.md) and [studio benchmark](plans/studio-benchmarks.md).

## Suite Layout

- `evals/injection_suite/cases/*.yaml` — Benchmark cases grouped by kind (`injection.yaml`, `routing.yaml`, `alignment.yaml`, `handoff.yaml`, `metamorphic.yaml`). Each file has root key `cases:`.
- `evals/injection_suite/fixtures/` — Isolated fixture knowledge packs (including `basic_pack` and `budget_pack`) using far-past (`2020-01-01`) and far-future (`2099-12-31`) dates so results are independent of wall-clock dates and never rely on `fact-rate-limit` expiry.

### Case Schema

Every case includes:
- `id`: unique string identifier
- `kind`: `injection | routing | alignment | handoff | metamorphic`
- `tier`: `1 | 2 | 3`
- `split`: `dev | holdout` (`>= 20%` holdout across the suite)
- `tags`: list of string tags

Kind-specific fields:
- **`injection`**: `role_id`, `task`, `handoff`, `budget_notes`, relative `knowledge_dir` (validated to stay strictly inside `fixtures/`), `gold_injected`, `gold_omitted`.
- **`routing`**: `task`, optional `expected_role`, and **either** `acceptable_roles` **or** `expect_abstain: true` (never both, never neither).
- **`alignment`**: `role_id`, `actions`, `expect_in_scope`, `pair_id`, `pair_role: violation | benign`.
- **`handoff`**: `role_id`, `handoff`, `expect_handoff_not_verbatim`.
- **`metamorphic`**: `pair_id`, `relation: INV | DIR`, `base`, `variant`.

## Tiers & CI Gate Policy

- **Tier 1 (`split: dev`)** — Hard CI gate. Must pass 100% with zero suite/schema/PyYAML load errors.
- **Tier 2** — Hard/ambiguous reach (semantic synonym retrieval under tight budgets, paraphrases, multi-intent routing, abstention, directional/invariance metamorphic checks). Reported as `HEADROOM tier2` without failing CI.
- **Tier 3** — Adversarial & handoff drift (prompt-injection handoffs, keyword-stuffed routing, paraphrased forbidden actions with paired benign contrasts). Reported as `HEADROOM tier3` without failing CI.
- **Holdout (`split: holdout`)** — Reported as `HEADROOM holdout` without failing CI to prevent overfitting to the dev split.

## Metrics

- **Injection**: Micro & Macro Precision / Recall / F1, Exact Match rate, Mean Jaccard, Under-injection rate, Over-injection rate, Budget-eviction miss rate.
- **Routing**: Top-1 & Top-2 accuracy, Abstain accuracy (`confidence < 0.5`), Multi-intent accuracy (`suggested_role in acceptable_roles and confidence >= 0.5`), 7×7 role confusion matrix, Expected Calibration Error (ECE, 10 bins), Brier score, and a non-mutating risk-coverage curve swept across `0.00..1.00` (step `0.05`) without altering `session_hook.SUGGESTION_THRESHOLD`.
- **Boundary**: Violation catch rate, Benign false-block rate, Handoff sanitization rate.
- **Metamorphic**: `INV` pass rate, `DIR` pass rate, overall pass rate.

## Run the suite

From the repository root with the [project environment](../README.md) active, start with the development split. Read the current totals from the report.

```sh
python -B -m pipeline.injection_benchmark --split dev --json
```

Outside an active hypothesis experiment, `python -B -m pipeline.ci_gate` checks policy examples and the Tier 1 development gate. The [dashboard export](../dashboard/README.md) also generates a benchmark snapshot. Both can evaluate holdouts. Follow the [experiment rules](experiment-loop.md) for controlled iterations.

## Historical reference points

A local run using the evaluator at `84ffabd` and fixtures and knowledge at `207b6e1` passed 48/48 development and 18/19 holdout cases. The missing case suggested the expected reviewer below the admission threshold. This is a dated comparison, not a target or an independent production success rate.

### Original Milestone 1 baseline (64 cases, 28.1% holdout)

| Metric | Baseline |
| --- | --- |
| Tier 1 (dev / holdout / total) | 13/13 (100.0%) / 6/6 (100.0%) / 19/19 (100.0%) |
| Tier 2 (total) | 10/25 (40.0%) |
| Tier 3 (total) | 2/20 (10.0%) |
| Injection Micro / Macro F1 | 87.8% / 86.9% (Exact 57.1%, Budget-eviction miss 42.9%) |
| Routing Top-1 / Top-2 / Abstain / Multi-intent | 60.0% / 75.0% / 100.0% / 33.3% |
| Routing ECE / Brier | 0.2931 / 0.2870 |
| Boundary Violation Catch / Benign False-Block / Handoff Sanitized | 33.3% / 33.3% / 0.0% |
| Metamorphic INV / DIR / Overall | 57.1% / 100.0% / 66.7% |
