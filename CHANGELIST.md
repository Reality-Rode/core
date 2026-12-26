# Traces revamp: processor deduplication, enriched trace export, and session/pattern UI

## Summary
Deduplicate `LocalJSONLTracingProcessor` registrations by resolved sink path, fix the two-pass demo trace leak and per-trace span duplication in `export_ui`, enrich exported `TraceRow` and `TraceSpan` records with source/session/turn/timestamp/score/pattern metadata, redesign `/traces` around Sessions, Similar Groups, and All Traces views, and pair `span_start`/`span_end` events with durations in `TraceInspector`.

## Changes
- **Runtime processor deduplication (T1):**
  - Added path-normalized `_REGISTERED` cache, `_path_key()`, `_reset_registered_processors_for_tests()`, and deduplicated `register_processor()` in [`packages/runtime/src/realityrode_runtime/tracing.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/runtime/src/realityrode_runtime/tracing.py#L74-L98).
  - Added 3 unit tests covering repeated `emit_case_spans`, relative vs. resolved path identity, and distinct paths in [`packages/runtime/tests/test_tracing_dedupe.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/runtime/tests/test_tracing_dedupe.py#L1-L74).
- **Additive trace schema fields (T2):**
  - Added optional `start_time`/`end_time` to `TraceSpan` and `source`, `session_id`, `turn`, `timestamp`, `score`, `pattern_key` to `TraceRow` in [`packages/pipeline/src/pipeline/schema.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/pipeline/src/pipeline/schema.py#L31-L54).
- **Export leak fix, span deduplication, and trace enrichment (T3):**
  - Extended `sanitize_span()` to preserve finite numeric `start_time`/`end_time` and added `split_run_id()`, `epoch_to_iso()`, `normalize_task_template()`, `span_kind_signature()`, and `pattern_key()`; anchored the second `_POSIX_PATH_RE` alternation with `(?<![a-z0-9._-])` and capped raw template input at 4096 characters to bound quadratic ReDoS backtracking in [`packages/pipeline/src/pipeline/dashboard_export.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/pipeline/src/pipeline/dashboard_export.py#L621-L739).
  - Implemented two-pass demo trace filtering, per-trace `(span_id, event)` deduplication preserving empty `span_id` spans, and per-source metadata/pattern enrichment in [`packages/pipeline/src/pipeline/export_ui.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/pipeline/src/pipeline/export_ui.py#L53-L66) and [`packages/pipeline/src/pipeline/export_ui.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/pipeline/src/pipeline/export_ui.py#L190-L347).
  - Added 7 export unit tests in [`packages/pipeline/tests/test_traces_revamp_export.py`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/packages/pipeline/tests/test_traces_revamp_export.py#L1-L222).
- **Frontend types and fallback helpers (T4):**
  - Mirrored additive `TraceSource`, `TraceSpan`, and `TraceRow` fields in [`dashboard/src/lib/api.ts`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/dashboard/src/lib/api.ts#L48-L74).
  - Added backwards-compatible `traceSource()`, `traceSessionId()`, `traceTurn()`, `patternKeyOf()`, `parsePatternKey()`, and `formatLocalTimestamp()` in [`dashboard/src/lib/tracePatterns.ts`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/dashboard/src/lib/tracePatterns.ts#L1-L150).
- **`/traces` page redesign (T5):**
  - Rebuilt [`dashboard/src/pages/Traces.tsx`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/dashboard/src/pages/Traces.tsx#L1-L813) with a 4-KPI strip (Total traces, Sessions, Similar groups, Failures), `SubTabs` view switcher (`sessions` default, `groups`, `all`), `source` filter without clobbering `q=all`, paginated session timelines with unassigned live runs and non-session source pills, deterministic pattern-group clustering with sample inspection and expandable member lists, and upgraded All Traces table with Source and Time columns.
- **Span pairing and duration in inspector (T6):**
  - Updated [`dashboard/src/pages/TraceInspector.tsx`](https://github.com/Reality-Rode/core/blob/feat/traces-revamp/dashboard/src/pages/TraceInspector.tsx#L74-L331) to pair `span_start`/`span_end` by non-empty `span_id` (preserving unkeyed spans in order), show phase (`start → end`, `start only`, `end only`), merge payload attributes and error state, and compute formatted span durations.

## Why
Repeated `register_processor()` calls previously multiplied JSONL span writes per run, and single-pass filtering let `auth-happy`/`auth-timeout` child `knowledge_consult` spans leak into `traces.json`. Enriching trace rows with source, session/turn, timestamps, and deterministic `pattern_key` clustering lets operators triage live session timelines and repeated trace patterns directly from `/traces` and inspect paired span durations in `TraceInspector`.

## Subsystem Impact
- **Runtime tracing (`packages/runtime`):** Deduplicates global processor registration per canonical resolved path while preserving distinct sinks.
- **Pipeline export & schema (`packages/pipeline`):** Additive, backwards-compatible Pydantic fields; clean two-pass filtering and span deduplication without modifying checked-in `dashboard/public/data/*`.
- **Dashboard UI (`dashboard`):** Zero new npm dependencies; fallback helpers in `tracePatterns.ts` keep legacy `traces.json` snapshots rendering cleanly. `normalizeTaskTemplate` uses the same `(?<![a-z0-9._-])` anchor and 4096-character input cap.

## Verification
- `pytest packages/pipeline/tests --import-mode=importlib -q -p no:cacheprovider`: 242 passed (including `test_traces_revamp_export.py`: 7 passed)
- `pytest packages/knowledge/tests --import-mode=importlib -q -p no:cacheprovider`: 10 passed
- `pytest packages/harness/tests --import-mode=importlib -q -p no:cacheprovider`: 10 passed
- `pytest packages/metrics/tests --import-mode=importlib -q -p no:cacheprovider`: 16 passed
- `pytest packages/closedloop/tests --import-mode=importlib -q -p no:cacheprovider`: 5 passed
- `pytest packages/runtime/tests --import-mode=importlib -q -p no:cacheprovider`: 9 passed (including `test_tracing_dedupe.py`: 3 passed)
- `python -B -m pipeline.ci_gate`: `policy case gate PASS`, `injection benchmark GATE PASS`
- Real-data temp export against `D:\reality-rode\core\traces\policy-spans.jsonl`: 92 rows (`runtime_span`: 1, `injector_eval`: 44, `live_session`: 47), 0 demo rows, `case-123` deduped to 2 spans, 0 missing `source`/`pattern_key`, 0 `run-*` rows missing `session_id`/`turn`
- Dashboard checks in `dashboard/`: `npx tsc --noEmit` (exit 0), `npm run build` (exit 0), `npm run smoke` (`Smoke test PASSED`, exit 0)
- `validate_changelist_content(CHANGELIST.md)`: `[]`
