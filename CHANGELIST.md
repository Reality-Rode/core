# Dashboard readability and evidence drill-down

## Summary

Overview now answers three questions. Did the work achieve its goal? What needs attention? How much did completed work cost? It separates independently verified jobs from recorded run checks, practice scenarios and owner approval.

Quality checks explains what each scenario tested, what happened and why it passed or failed. For example, the system can suggest the correct reviewer yet miss the required confidence threshold. Select a result for its explanation, then open **Technical details** for the original values. Search accepts both plain language and original IDs.

## Changes

### Understanding results

- [`dashboard/src/pages/Overview.tsx:L54-L116`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Overview.tsx#L54-L116) — Separate verified jobs, reported runs and practice checks. Preserve the last successful figures when a refresh fails.
- [`dashboard/src/pages/Evals.tsx:L18-L66`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Evals.tsx#L18-L66) — Search by description or reference, filter by source, group related attempts and restore the list after a drill-down.
- [`dashboard/src/pages/Correlation.tsx:L92-L99`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Correlation.tsx#L92-L99) — Separate agreement with recorded checks from comparisons against independent evidence.
- [`dashboard/src/pages/Economics.tsx:L4-L7`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Economics.tsx#L4-L7) — Show completions, retries, cost coverage and individual receipts in the same view.
- [`dashboard/src/pages/Agents.tsx:L26-L29`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Agents.tsx#L26-L29) — List live and practice results separately for each role, policy and system component.
- [`dashboard/src/pages/AgentDetail.tsx:L134-L140`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/AgentDetail.tsx#L134-L140) — Link results to their evidence and stack outcomes beneath long names on narrow screens.
- [`dashboard/src/pages/Traces.tsx:L1-L2`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Traces.tsx#L1-L2) — Group activity into readable sessions and explain missing or ambiguous links.
- [`dashboard/src/pages/TraceInspector.tsx:L179-L201`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/TraceInspector.tsx#L179-L201) — Describe each activity and step in plain language while retaining the original identifiers.
- [`dashboard/src/pages/Workflow.tsx:L61-L75`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Workflow.tsx#L61-L75) — Explain current steps, pauses, next actions and previous attempts.
- [`dashboard/src/pages/Knowledge.tsx:L121-L132`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Knowledge.tsx#L121-L132) — Distinguish document coverage from the number of times instructions were supplied.
- [`dashboard/src/pages/Experiments.tsx:L16-L37`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Experiments.tsx#L16-L37) — Distinguish rejected proposals from execution errors and flag missing measurements.
- [`dashboard/src/pages/Studio.tsx:L1110-L1116`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Studio.tsx#L1110-L1116) — Show affected records, proposal states and gains and losses from preview checks.
- [`dashboard/src/pages/Settings.tsx:L16-L88`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/pages/Settings.tsx#L16-L88) — Show source availability, a visual key and an organization-specific preference for technical details.

### Shared presentation

- [`dashboard/src/components/InjectionBenchmark.tsx:L359-L398`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/InjectionBenchmark.tsx#L359-L398) — Break down required and reserved scenarios by behavior and connect matrix counts to the exact contributing cases.
- [`dashboard/src/components/ResultDetails.tsx:L1-L65`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/ResultDetails.tsx#L1-L65) — Present the test, expectation, observation, reason, possible impact and next action before technical evidence.
- [`dashboard/src/components/JobSummary.tsx:L1-L35`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/JobSummary.tsx#L1-L35) — Show how many jobs have independent evidence and keep owner approval separate.
- [`dashboard/src/components/EfficiencySummary.tsx:L1-L42`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/EfficiencySummary.tsx#L1-L42) — Explain the cost per completion and how many runs have matched comparisons.
- [`dashboard/src/components/TokenLedger.tsx:L98-L114`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/TokenLedger.tsx#L98-L114) — Count receipts once and distinguish measured usage from missing or ambiguous records.
- [`dashboard/src/components/RecordType.tsx:L1-L33`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/RecordType.tsx#L1-L33) — Pair a visible type label with a consistent icon and color family.
- [`dashboard/src/components/StateMark.tsx:L1-L14`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/StateMark.tsx#L1-L14) — Communicate outcomes with symbols and words independently of record type.
- [`dashboard/src/components/icons.tsx:L4-L16`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/icons.tsx#L4-L16) — Expose the shared icon set for both records and states.
- [`dashboard/src/components/shell.tsx:L62-L99`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/shell.tsx#L62-L99) — Group destinations by task and add a keyboard-accessible phone menu.
- [`dashboard/src/components/ui.tsx:L427-L436`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/components/ui.tsx#L427-L436) — Share status rendering and keep keyboard focus within visible drawer controls.

### Display logic

- [`dashboard/src/lib/api.ts:L133-L158`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/api.ts#L133-L158) — Describe optional explanations, counts and evidence references while supporting older snapshots.
- [`dashboard/src/lib/benchmarkSummary.ts:L1-L52`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/benchmarkSummary.ts#L1-L52) — Calculate scenario totals and select the cases counted in each matrix cell.
- [`dashboard/src/lib/checkLists.ts:L1-L82`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/checkLists.ts#L1-L82) — Group attempts by source, prioritize exact matches and order dated failures.
- [`dashboard/src/lib/checkView.ts:L1-L281`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/checkView.ts#L1-L281) — Translate the recorded scoring rule and observation without recomputing the verdict.
- [`dashboard/src/lib/detailPreference.ts:L1-L23`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/detailPreference.ts#L1-L23) — Scope detail visibility to the active organization with a fallback when browser storage is unavailable.
- [`dashboard/src/lib/displayNames.ts:L1-L69`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/displayNames.ts#L1-L69) — Replace known technical names and use safe fallbacks for opaque identifiers.
- [`dashboard/src/lib/efficiency.ts:L1-L51`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/efficiency.ts#L1-L51) — Include unsuccessful closed runs in costs and preserve the sign and coverage of comparisons.
- [`dashboard/src/lib/organizationPath.ts:L1-L7`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/organizationPath.ts#L1-L7) — Keep the current section when switching organizations and clear previous record selections.
- [`dashboard/src/lib/scoreAgreement.ts:L1-L15`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/scoreAgreement.ts#L1-L15) — Handle duplicate scores, insufficient pairs and unavailable comparisons explicitly.
- [`dashboard/src/lib/visualKinds.ts:L1-L70`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/lib/visualKinds.ts#L1-L70) — Define 25 record labels, their icons and six color families separately from outcome states.

### Pipeline reporting

- [`packages/pipeline/src/pipeline/dashboard_case_titles.py:L1-L143`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/dashboard_case_titles.py#L1-L143) — Provide reviewed questions for all 67 built-in scenarios.
- [`packages/pipeline/src/pipeline/dashboard_records.py:L1-L173`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/dashboard_records.py#L1-L173) — Define safe display metadata and suppress references when matches are ambiguous.
- [`packages/pipeline/src/pipeline/dashboard_export.py:L622-L633`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/dashboard_export.py#L622-L633) — Count eligible practice and live records separately and use valid event times for latest activity.
- [`packages/pipeline/src/pipeline/export_ui.py:L486-L511`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/export_ui.py#L486-L511) — Identify each result source and link only to matching evidence from the selected organization.
- [`packages/pipeline/src/pipeline/injection_benchmark.py:L519-L531`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/injection_benchmark.py#L519-L531) — Export the scoring branch, cutoff, matrix contributions and approved built-in references without changing scoring.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L785-L786`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/src/pipeline/role_injection_export.py#L785-L786) — Carry the original activity identity to the exporter when explicitly requested.

### Client regression coverage

- [`dashboard/scripts/benchmark-summary.test.mjs:L1-L39`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/benchmark-summary.test.mjs#L1-L39) — Check required subsets, overall totals and matrix membership.
- [`dashboard/scripts/check-lists.test.mjs:L1-L46`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/check-lists.test.mjs#L1-L46) — Check source grouping, repeated attempts, search and failure ordering.
- [`dashboard/scripts/check-view.test.mjs:L1-L115`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/check-view.test.mjs#L1-L115) — Exercise low-confidence matches, expected violations, custom cases and refusal outcomes.
- [`dashboard/scripts/display-names.test.mjs:L1-L34`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/display-names.test.mjs#L1-L34) — Check readable names, timestamps and missing metadata.
- [`dashboard/scripts/efficiency.test.mjs:L1-L33`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/efficiency.test.mjs#L1-L33) — Test costs, retry counts, incomplete pricing and signed differences.
- [`dashboard/scripts/organization-path.test.mjs:L1-L11`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/organization-path.test.mjs#L1-L11) — Prevent organization switches from carrying over search terms and selected records.
- [`dashboard/scripts/score-agreement.test.mjs:L1-L18`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/score-agreement.test.mjs#L1-L18) — Check how agreement and independent comparisons handle limited evidence.
- [`dashboard/scripts/visual-kinds.test.mjs:L1-L60`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/scripts/visual-kinds.test.mjs#L1-L60) — Verify type coverage, contrast and status labels.

### Pipeline regression coverage

- [`packages/pipeline/tests/test_dashboard_agent_counts.py:L1-L49`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_agent_counts.py#L1-L49) — Check eligible counts and the most recent valid live record.
- [`packages/pipeline/tests/test_dashboard_benchmark_reasons.py:L1-L207`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_benchmark_reasons.py#L1-L207) — Cover scoring branches, custom fixtures, matrix axes and approved public references.
- [`packages/pipeline/tests/test_dashboard_case_titles.py:L1-L18`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_case_titles.py#L1-L18) — Require reviewed titles for built-in scenarios and guard against custom ID collisions.
- [`packages/pipeline/tests/test_dashboard_records.py:L1-L65`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_records.py#L1-L65) — Exercise reference scoping, invalid times and duplicate suppression.
- [`packages/pipeline/tests/test_dashboard_role_links.py:L1-L17`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_role_links.py#L1-L17) — Verify that optional trace identity excludes private text.
- [`packages/pipeline/tests/test_dashboard_sources.py:L1-L139`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_dashboard_sources.py#L1-L139) — Check source counts and reject stale or mismatched activity evidence.
- [`packages/pipeline/tests/test_export_ui_redaction.py:L103-L106`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_export_ui_redaction.py#L103-L106) — Verify public activity links and exclude internal matching fields.
- [`packages/pipeline/tests/test_org_runtime.py:L255-L283`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_org_runtime.py#L255-L283) — Check that similarly named runs from other organizations stay out of the selected report.
- [`packages/pipeline/tests/test_action_checks.py:L83-L86`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_action_checks.py#L83-L86) — Verify the approval source and original action-check fields.
- [`packages/pipeline/tests/test_creative_memory_checks.py:L107-L110`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_creative_memory_checks.py#L107-L110) — Verify the memory source and original saved-preference checks.
- [`packages/pipeline/tests/test_shadow_scenarios.py:L77-L81`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_shadow_scenarios.py#L77-L81) — Verify the shadowing source and the original scenario results.
- [`packages/pipeline/tests/test_studio_evaluation_cli.py:L353-L356`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_studio_evaluation_cli.py#L353-L356) — Check the Studio source alongside existing evidence assertions.
- [`packages/pipeline/tests/test_studio_playtest_export.py:L132-L136`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_studio_playtest_export.py#L132-L136) — Check the playtest source and original supervised replay fields.
- [`packages/pipeline/tests/test_workflow_recovery_checks.py:L72-L75`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/packages/pipeline/tests/test_workflow_recovery_checks.py#L72-L75) — Check the recovery source and preserve the original recovery expectations.

### Styling, documentation and continuous integration

- [`dashboard/src/styles.css:L124-L158`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/src/styles.css#L124-L158) — Define record and status colors, focus indicators, forced-color rules and responsive role tables.
- [`dashboard/README.md:L17-L22`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/README.md#L17-L22) — Document result inspection, local verification and separate snapshot exports.
- [`docs/ui-spec.md:L27-L44`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/docs/ui-spec.md#L27-L44) — Map each destination to its user question and illustrate how to read the results.
- [`docs/metrics.md:L20-L33`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/docs/metrics.md#L20-L33) — Define populations, missing values, cost calculations and the limits of each measure.
- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/dashboard/package.json#L8) — Run all dashboard test files through one Node test command.
- [`.github/workflows/ci.yml:L164`](https://github.com/Reality-Rode/core/blob/406bec86d7c3db45b38d60a9b6d522f99dfb4fcd/.github/workflows/ci.yml#L164) — Run the dashboard suite before the production build on pull requests.

## Why

A pass can mean that a system correctly spotted a violation, that a run met its recorded rules or that a separate check confirmed the intended effect. Combining these makes it easy to overstate performance. Each summary now identifies its population, shows missing evidence and gives readers a way to inspect the supporting records.

Icons and labels identify recurring objects. The six record color families stay separate from success, warning and failure states so a policy keeps its identity regardless of its outcome.

## Subsystem Impact

- **Dashboard** — Updates all eleven destinations and both record detail pages. Readers can keep technical details expanded per organization.
- **Pipeline reporting** — Adds optional metadata while preserving existing benchmark scores and gate decisions. Only approved built-in case references are offered for copying and linking. Custom cases open inline.
- **Scope** — No new dependencies, scoring thresholds, authorization changes or generated organization data.

## Verification

From `dashboard` with Node 22.20.0, all three commands passed.

- `npm.cmd test` — 46 tests passed.
- `npm.cmd run build` — TypeScript and Vite passed. Vite reported configuration compatibility and large bundle warnings.
- `npm.cmd run smoke` — The dashboard and metrics endpoints returned HTTP 200.

From `packages/pipeline` with the workspace Python environment, the following checks passed.

- `python -B -m pytest -q --tb=line` — 1,055 tests passed on the integrated candidate before the final custom routing cases were added.
- `python -B -m pytest -q --tb=line (Get-ChildItem tests -Filter 'test_dashboard_*.py').FullName tests/test_export_ui_redaction.py tests/test_org_runtime.py` — 81 focused tests passed on the final reporting code.

Compared all 67 original scenario records, summary values, matrices and gate decisions against saved baseline reports under standard and restricted role sets. The original values matched in both configurations.

Browser checks with sample data covered all eleven destinations at desktop and phone widths, keyboard navigation, organization switching, search, filtered Back navigation, activity links and custom cases. Reader comprehension testing and a full forced-colors walkthrough remain outstanding.
