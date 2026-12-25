# Changelist: Dashboard UX Polish (T1-T10)

## Summary

Polishes the RealityRode dashboard across all 9 active views with a shared icon and UI primitive layer, WCAG AA muted contrast, sticky navigation and facet bars, URL-synced pagination/filtering/tab state, slide-over drawers for traces and company notes, semantic status/span badges with legends, and CSS-token-driven charts (zero new npm dependencies).

## Changes

- [dashboard/src/components/icons.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/components/icons.tsx#L1-L92): Added curated lucide-react icon wrappers with uniform 16px sizing, 1.75 stroke width, and aria-hidden defaults.
- [dashboard/src/components/ui.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/components/ui.tsx#L1-L526): Added shared StatusBadge, SpanKindBadge, spanKindOf, spanKindMeta, LegendBar, PaginationBar, SubTabs, CollapsibleSection, ChipList, Drawer, and traceSessionGroup helpers.
- [dashboard/src/styles.css](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/styles.css#L19-L20): Darkened --color-muted to #676761 for WCAG AA contrast.
- [dashboard/src/components/shell.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/components/shell.tsx#L1-L128): Made sidebar and h-14 top bar sticky, and replaced duplicate ListChecks icons with GitBranch (Workflow) and ClipboardCheck (Evals).
- [dashboard/src/pages/Traces.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Traces.tsx#L1-L334): Added sticky facet bar (search, agent, pass/fail/unknown status, none/session/agent grouping), URL-synced pagination, and desktop slide-over Drawer preview.
- [dashboard/src/pages/TraceInspector.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/TraceInspector.tsx#L1-L244): Exported shared TraceDetailView with sticky summary header, SpanKindBadge, per-kind LegendBar, ChipList for injected_ids, errors-only toggle, and preserved full-page compare mode.
- [dashboard/src/pages/Evals.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Evals.tsx#L1-L324): Added sticky KPI strip and URL-synced SubTabs (overview, diagnostics, cases, matrix), defaulting to matrix when ?q is present, plus paginated Harness Matrix with sticky thead.
- [dashboard/src/components/InjectionBenchmark.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/components/InjectionBenchmark.tsx#L1-L577): Split views by active tab, wired confusion-matrix cell clicks to ?tab=cases&expected&actual with clearable filter pill and diagonal/off-diagonal LegendBar, replaced hardcoded chart hex colors with CSS tokens, and paginated per-case drilldown.
- [dashboard/src/pages/Workflow.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Workflow.tsx#L1-L343): Added ChipList for injected/omitted IDs, clamped handoff with expand/collapse toggle, step StatusBadge + LegendBar, 15/page turns pagination, and removed stepBadgeClass.
- [dashboard/src/pages/Knowledge.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Knowledge.tsx#L1-L315): Added URL-synced docs/proposals SubTabs, search/type/owner filters, compact density toggle, and Drawer document reader.
- [dashboard/src/pages/Agents.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Agents.tsx#L1-L165): Added category icons (UserCheck, ShieldCheck, Cog), CollapsibleSection per category with pass/fail summaries, status filter pills, and removed statusBadgeClass.
- [dashboard/src/pages/AgentDetail.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/AgentDetail.tsx#L1-L188): Added URL-synced evals/traces SubTabs with PaginationBar, StatusBadge, and removed statusBadgeClass.
- [dashboard/src/pages/Experiments.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Experiments.tsx#L1-L306): Added decision and family facet pills, StatusBadge + LegendBar, sticky thead, pagination, expandable clamped Reason cells, and removed decisionClass.
- [dashboard/src/pages/Overview.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Overview.tsx#L1-L306): Added KPI card icons, capped proposals preview to 5 with View all link to /knowledge?tab=proposals, and added sparkline tooltips with min/max labels.
- [dashboard/src/pages/Correlation.tsx](https://github.com/Reality-Rode/core/blob/feat/dashboard-ux/dashboard/src/pages/Correlation.tsx#L1-L195): Split scatter plot into Recorded pass (var(--color-pass)) and Recorded fail (var(--color-fail)) series with Legend and added table pagination above 25 rows.

## Why

Large trace, eval, and experiment tables lacked pagination, sticky headers, and consistent status/span visual semantics, while duplicated badge helpers and hardcoded chart hex colors drifted from theme tokens. Centralizing UI primitives and URL-synced navigation makes every dashboard view faster to scan and deep-link without adding any external dependencies.

## Subsystem Impact

- **Dashboard UI (`dashboard/src/**`):** Pure frontend presentation, filtering, pagination, and accessibility upgrades; preserves all existing routes, `/data/*.json` schemas, `/api/notes` endpoints, and `package.json`/`package-lock.json`.
- **Python pipeline (`packages/**`):** Unchanged; all 6 package test suites and `pipeline.ci_gate` remain green.

## Verification

- `npx tsc --noEmit` in `dashboard/`: exit 0 (0 TypeScript errors).
- `npm run build` in `dashboard/`: exit 0 (`vite build` succeeded in 702ms).
- `npm run smoke` in `dashboard/`: exit 0 (`Smoke test PASSED`).
- Hygiene checks across `dashboard/src`: 0 matches for `statusBadgeClass|decisionClass|stepBadgeClass|#3b82f6|#2563eb` and 0 matches for `ListChecks` in `dashboard/src/components/shell.tsx`.
- `pytest --import-mode=importlib -q` across all 6 packages: `pipeline` (204 passed), `knowledge` (10 passed), `harness` (10 passed), `metrics` (16 passed), `closedloop` (5 passed), `runtime` (6 passed) — 251 passed total.
- `python -B -m pipeline.ci_gate`: `injection benchmark GATE PASS` (exit 0).
- `validate_changelist_content(CHANGELIST.md)`: `[]` (0 violations).
