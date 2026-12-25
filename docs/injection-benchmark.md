# Injection & Role-Routing Benchmark Suite (Milestone 1)

## Overview

The Injection & Role-Routing Benchmark Suite measures the Reality Rode context-injection pipeline (`pipeline.injector.build_pack`), alignment boundary scorer (`pipeline.alignment.score_alignment`), and role router (`pipeline.session_hook.suggest_role`) across three difficulty tiers and five evaluation kinds without modifying the underlying pipeline code.

## Suite Layout

- `evals/injection_suite/cases/*.yaml` — Benchmark cases grouped by kind (`injection.yaml`, `routing.yaml`, `alignment.yaml`, `handoff.yaml`, `metamorphic.yaml`). Each file has root key `cases:`.
- `evals/injection_suite/fixtures/` — Isolated fixture knowledge packs (`basic_pack`, `budget_pack`) using far-past (`2020-01-01`) and far-future (`2099-12-31`) dates so results are independent of wall-clock dates and never rely on `fact-rate-limit` expiry.

### Case Schema

Every case includes:
- `id`: unique string identifier
- `kind`: `injection | routing | alignment | handoff | metamorphic`
- `tier`: `1 | 2 | 3`
- `split`: `dev | holdout` (`>= 20%` holdout across the suite)
- `tags`: list of string tags

Kind-specific fields:
- **`injection`**: `role_id`, `task`, `handoff`, `budget_notes`, relative `knowledge_dir` (validated to stay strictly inside `fixtures/`), `gold_injected`, `gold_omitted`.
- **`routing`**: `task`, `expected_role`, and **either** `acceptable_roles` **or** `expect_abstain: true` (never both, never neither).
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

## CLI & Dashboard Usage

```powershell
# Run benchmark suite (prints JSON to stdout; writes nothing unless --out is passed)
.\.venv\Scripts\python.exe -B -m pipeline.injection_benchmark --json

# Run CI gate (policy cases + Tier 1 dev benchmark gate + Tier 2/3/holdout headroom)
.\.venv\Scripts\python.exe -B -m pipeline.ci_gate

# Export UI data (writes dashboard/public/data/injection_benchmark.json and appends summary to history.jsonl)
.\.venv\Scripts\python.exe -B -m pipeline.export_ui

# Build dashboard
cd dashboard; npm run build
```

## Milestone 1 Baseline (64 Cases, 28.1% Holdout)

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
