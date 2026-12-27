# Context and token-runaway watchdog

## Summary

Add a read-only `role-monitor` and a deterministic watchdog that detects excessive context growth, repeated tool calls, circular edits, and API call fan-out.

## Changes

- [`packages/knowledge/src/knowledge/schema.py`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/packages/knowledge/src/knowledge/schema.py#L1-L92) — Add optional model hints and validated watchdog configuration.
- [`knowledge/policy-token-runaway-guard.md`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/knowledge/policy-token-runaway-guard.md#L1-L14) — Define token runaway, reset, and telemetry privacy policy.
- [`knowledge/roles/role-monitor.md`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/knowledge/roles/role-monitor.md#L1-L33) — Add the read-only monitor role with narrow routing keywords.
- [`knowledge/workflows/feature-delivery.md`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/knowledge/workflows/feature-delivery.md#L1-L29) — Enable the watchdog while preserving the six workflow steps.
- [`packages/pipeline/src/pipeline/watchdog.py`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/packages/pipeline/src/pipeline/watchdog.py#L1-L596) — Implement deterministic detection, bounded redacted telemetry, and monitor payloads.
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/packages/pipeline/src/pipeline/session_hook.py#L1-L1940) — Record watchdog telemetry, add the watchdog command, and enforce the reset latch.
- [`evals/roles/role-monitor.yaml`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/evals/roles/role-monitor.yaml#L1-L81) — Add monitor injection, forbidden-action, and watchdog evaluation cases.
- [`packages/pipeline/tests/test_watchdog.py`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/packages/pipeline/tests/test_watchdog.py#L1-L525) — Cover watchdog rules, privacy, session integration, and evaluations.
- [`packages/pipeline/src/pipeline/role_injection_export.py`](https://github.com/Reality-Rode/core/blob/feat/role-monitor-watchdog/packages/pipeline/src/pipeline/role_injection_export.py#L1-L680) — Score watchdog and forbidden-action sidecar evaluation cases.

- Rework #1: Preserve unconsumed monitor invocations until polling, allow periodic cadence check-ins during ongoing warnings, and use recorded event calls as a floor for API fan-out.

## Why

Long-running agent sessions can consume excessive context or repeat unproductive work. The watchdog stops these sessions deterministically and requires explicit acknowledgment after context compaction, while storing only minimal redacted telemetry.

## Subsystem Impact

Knowledge schema and documents, pipeline session lifecycle, and role evaluation exports. The feature-delivery workflow keeps its six linear steps. No dependencies were added.

## Verification

- `python -B -m pytest --import-mode=importlib -q -p no:cacheprovider packages/knowledge/tests packages/pipeline/tests/test_watchdog.py packages/pipeline/tests/test_session_hook.py packages/pipeline/tests/test_role_injection_export.py packages/pipeline/tests/test_knowledge_coverage.py` — 104 passed.
- `python -B -m pipeline.ci_gate --knowledge-dir D:\reality-rode\worktrees\role-monitor\knowledge` — exit 0; policy case gate and injection benchmark gate passed.
- `validate_changelist_content` and verification of every line link against the actual file lengths.
- Full suite: `python -B -m pytest --import-mode=importlib -q -p no:cacheprovider` — 429 passed, 1 failed because the new policy text matched an unknown-topic search test. After rewording the policy, the targeted tests plus `packages/pipeline/tests/test_pipeline.py` passed (107 passed).
- Rework #1: targeted pytest on `test_watchdog.py`, `test_session_hook.py`, `test_role_injection_export.py`, and `test_knowledge_coverage.py` — 94 passed; `pipeline.ci_gate` — exit 0.
