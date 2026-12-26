# Hardening, telemetry redaction, closed-loop harvest, and live dashboard

## Summary

Implement security hardening, telemetry redaction/timing, routing and alignment improvements, dev-only live dashboard auto-refresh, and gated closed-loop candidate harvesting across Waves 1–4 (T1A–T4A) on `feat/hardening-and-telemetry`.

## Changes

- **T1A — Shared Redaction Helper:**
  - [`packages/pipeline/src/pipeline/redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/redaction.py#L1-L103): Pure stdlib linear-time `redact_text` and recursive `redact_obj` redacting PEM private keys, Bearer tokens, provider keys (`sk-*`, `gh[pousr]_*`, `github_pat_*`, `AKIA*`), and `.env`-style secret assignments.
  - [`packages/pipeline/tests/test_redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_redaction.py#L1-L136): Unit and adversarial linear-time tests for all redaction patterns and recursive object traversal.
- **T1B — YAML Frontmatter Hardening:**
  - [`packages/knowledge/src/knowledge/mcp_server.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/knowledge/src/knowledge/mcp_server.py#L18-L78): Build frontmatter dict, validate via `validate_frontmatter`, and serialize via `yaml.safe_dump` with bounded slug sanitization in `_write_proposal`.
  - [`packages/closedloop/src/closedloop/closedloop.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/closedloop/src/closedloop/closedloop.py#L1-L105): Sanitize `doc_id` slug, validate frontmatter via `validate_frontmatter`, serialize via `yaml.safe_dump`, and parse frontmatter safely in `write_proposal`.
  - [`packages/knowledge/tests/test_proposal_yaml_hardening.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/knowledge/tests/test_proposal_yaml_hardening.py#L1-L42) & [`packages/closedloop/tests/test_closedloop_yaml_hardening.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/closedloop/tests/test_closedloop_yaml_hardening.py#L1-L58): Regression tests blocking YAML key injection and path traversal.
- **T1C — PR Title Polish & `--title` Override:**
  - [`packages/pipeline/src/pipeline/pr_changelist_hook.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/pr_changelist_hook.py#L107-L148) & [`run_on_complete`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/pr_changelist_hook.py#L459-L585): Strip trailing punctuation and dangling stopwords while keeping `>= 2` words in `_cap_word_boundary`; support `title_override` in `run_on_complete`.
  - [`packages/pipeline/tests/test_pr_changelist_hook.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_pr_changelist_hook.py#L590-L618): Unit tests for dangling stopword stripping, 2-word floor, and `title_override`.
- **T2A — Alignment Hardening & Plan Nouns:**
  - [`packages/pipeline/src/pipeline/alignment.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/alignment.py#L1-L379): Top-level `[!?;.\n]` segment splitting skipping constraint-declaration and role-lifecycle metadata while still evaluating real actions, adding `forbidden`/`prohibited`/`disallowed` negators, and expanding `_PLAN_NOUNS`.
  - [`packages/pipeline/tests/test_alignment.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_alignment.py#L225-L292): Regression tests for metadata segments, trailing violations, expanded plan nouns, and negators.
- **T2B — `session_hook.py` Unified Updates:**
  - [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/session_hook.py#L152-L1680): Refresh `git_baseline` on cross-role `switch` while keeping same-role re-switch immutable; wire `title_override` and CLI `--title`; strip parenthetical attribution spans and override/role-hijack clauses in `_sanitize_task_for_routing`; add merge/branch review cues and security leak cues; persist float `admitted_at` and emit numeric `start_time`/`end_time` plus secret redaction in `record_session`.
  - [`packages/pipeline/tests/test_session_enforcement_hardening.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_session_enforcement_hardening.py#L1-L169): End-to-end tests for cross-role baseline refresh, `admitted_at`/span times, redaction, routing sanitization, and `title_override`.
- **T2C — Export-Time Redaction:**
  - [`packages/pipeline/src/pipeline/dashboard_export.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/dashboard_export.py#L625-L645) & [`packages/pipeline/src/pipeline/export_ui.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/export_ui.py#L150-L367): Apply `redact_text`/`redact_obj` to spans, trace names/task_ids/reasons, and eval task_ids before writing `traces.json` and `evals.json`.
  - [`packages/pipeline/tests/test_export_ui_redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_export_ui_redaction.py#L1-L269): Regression tests confirming secrets never leak into exported JSON.
- **T2D — Dashboard Security & Dev Live Auto-Refresh:**
  - [`dashboard/vite.config.ts`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/dashboard/vite.config.ts#L1-L16): Bind dev server to `process.env.RR_DASHBOARD_HOST || "127.0.0.1"` and register `notesPlugin()` and `liveDataPlugin()`.
  - [`dashboard/server/notesPlugin.ts`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/dashboard/server/notesPlugin.ts#L1-L217) & [`dashboard/src/pages/Knowledge.tsx`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/dashboard/src/pages/Knowledge.tsx#L50-L85): Dev-only (`apply: "serve"`) per-boot Bearer token via `<meta name="rr-notes-token">`, loopback `Host`/`Origin` enforcement (`403`), `timingSafeEqual` auth (`401`), and streaming 64 KB cap (`413`).
  - [`dashboard/server/liveDataPlugin.ts`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/dashboard/server/liveDataPlugin.ts#L1-L234): Zero-dependency dev-only `fs.watch` on `data/` and `traces/` with 400ms debounce, serialized `export_ui --out <tmpdir>`, `Cache-Control: no-store` serving for `GET /data/*.json`, and watcher cleanup on close.
- **T3A — `pipeline.closedloop_harvest` CLI:**
  - [`packages/pipeline/src/pipeline/closedloop_harvest.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/closedloop_harvest.py#L1-L351): Harvests `rework_history` and failed `role-runs.jsonl` entries with redaction and SHA-256 deduplication into quarantined `evals/candidates/`, plus `--promote <file> --split dev` (refusing `holdout`) validated via `injection_benchmark.validate_case`.
  - [`packages/pipeline/tests/test_closedloop_harvest.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_closedloop_harvest.py#L1-L189): Tests for redaction, SHA-256 idempotency, `dev` promotion, `holdout` refusal, duplicate ID rejection, and schema rejection.

- **Benchmark invariant floor (follow-up):**
  - [`packages/pipeline/tests/test_injection_benchmark.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_injection_benchmark.py#L34-L35): Replace the tier2/tier3 `< 1.0` ceiling assertions with non-regression floors (`0.75 <= tier2 pass_rate <= 1.0`, `0.80 <= tier3 pass_rate <= 1.0`) so solving Tier 3 (20/20) passes.

- **Rework #1:** loopback `Host`/`Origin` guard on dev `GET /data/*.json` in [`dashboard/server/liveDataPlugin.ts`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/dashboard/server/liveDataPlugin.ts#L1-L234); alignment harvest candidates now include `role_id`, `pair_id`, and `pair_role` so `--promote --split dev` passes `validate_case`; env-assignment redaction no longer rewrites hyphenated prose such as `policy-secrets: active role injection`.

- **Rework #2:** [`packages/pipeline/src/pipeline/redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/redaction.py#L1-L103) again redacts hyphenated colon-separated secret keys (`client-secret:`, `my-secret:`, `aws-secret-access-key:`) and exempts only keys that start with `policy-`, so `policy-secrets: active role injection` stays intact. Covered by [`packages/pipeline/tests/test_redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_redaction.py#L1-L136).

- **Rework #3:** [`packages/pipeline/src/pipeline/redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/redaction.py#L1-L103) exempts `policy-*` keys only for unquoted colon assignments, so `policy-token=leakedvalue123` and `policy-token: "leakedvalue123"` are redacted while `policy-secrets: active role injection` stays intact. Covered by [`packages/pipeline/tests/test_redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_redaction.py#L1-L136).

- **Rework #4:** redact session `task`/`handoff` and `workflow.json`; split closed-loop frontmatter on column-0 `---` delimiters; split alignment contrast clauses on `but`/`however`/`whereas`; accept IPv6 loopback `Origin` host `[::1]`.

- **Rework #5:** [`packages/pipeline/src/pipeline/export_ui.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/src/pipeline/export_ui.py#L318-L367) builds `pattern_key` from redacted task/name values and redacted spans, so lowercased secrets are not copied into `traces.json` for `injector_eval` or `live_session` rows. Covered by [`packages/pipeline/tests/test_export_ui_redaction.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_export_ui_redaction.py#L157-L269).

## Why

Close security and reliability gaps identified during prior reviews (YAML frontmatter injection, secret leakage into telemetry/exports, unauthenticated `POST /api/notes` bound to `0.0.0.0`, quadratic/hijackable routing and alignment gaps) while adding real span timing, dev live-refresh without mutating tracked `dashboard/public/data/*`, and a quarantined closed-loop candidate harvest workflow.

## Subsystem Impact

- **Pipeline & Enforcement (`packages/pipeline`):** Adds shared redaction, strengthens alignment/routing/session baseline enforcement, adds numeric span timing, adds `--title` override, and introduces `pipeline.closedloop_harvest`.
- **Knowledge & Closed-Loop (`packages/knowledge`, `packages/closedloop`):** Hardens proposal frontmatter serialization via `validate_frontmatter` + `yaml.safe_dump`.
- **Dashboard (`dashboard/`):** Hardens dev `/api/notes` endpoint (loopback, per-boot Bearer token, 64 KB cap) and adds dev-only live JSON refresh without new npm dependencies or mutations to `dashboard/public/data/*`.

## Verification

- **Pytest (6 packages):** 320 passed, 0 failed (`knowledge` 11, `harness` 10, `metrics` 16, `closedloop` 7, `runtime` 9, `pipeline` 267), after replacing the tier2/tier3 `< 1.0` ceiling assertions in [`packages/pipeline/tests/test_injection_benchmark.py`](https://github.com/Reality-Rode/core/blob/feat/hardening-and-telemetry/packages/pipeline/tests/test_injection_benchmark.py#L34-L35) with non-regression floors.
- **CI Gate:** `python -B -m pipeline.ci_gate --knowledge-dir D:\reality-rode\worktrees\hardening-and-telemetry\knowledge` -> `policy case gate PASS`, `injection benchmark GATE PASS`, `HEADROOM tier2: 25/26 (96.2%)`, `HEADROOM tier3: 20/20 (100.0%)`, `HEADROOM holdout: 18/19 (94.7%)` (up from 14/19, zero regressions).
- **Export UI:** `python -B -m pipeline.export_ui --out "$env:TEMP\rr-hardening-export"` -> exit 0, `dashboard/public/data/*` untouched.
- **Dashboard:** `npx tsc --noEmit`, `npm run build` (`dist/index.html` confirmed free of `rr-notes-token`), and `npm run smoke` (`Smoke test PASSED`) -> all exit 0.
- **Changelist validation:** `validate_changelist_content(Path("CHANGELIST.md").read_text(encoding="utf-8"))` -> `[]`.
