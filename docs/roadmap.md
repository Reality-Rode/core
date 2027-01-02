# RealityRode roadmap

**Fix interruptions in Codex first.** Start with the failures that put a chat in the wrong workflow, block local planning or make an approval hard to understand. Keep isolation and review checks in place throughout. Resume comparative trials after these paths work in supervised sessions.

This is the **Core** queue. The [open issues](https://github.com/Reality-Rode/core/issues) and [open pull requests](https://github.com/Reality-Rode/core/pulls) show live ownership. Before starting, [claim one issue](issue-ownership.md). The [read-only check](issue-ownership.md#replay-a-snapshot) covers races, transfers and merge evidence in synthetic timelines ([#91](https://github.com/Reality-Rode/core/issues/91)). Coordinators still verify live comments and merge ancestry. The numbers 1–14 below identify long-term milestones. The table here sets the order for the next assignments.

## Next assignments

| Order | Work | When to start | What closes the issue |
| --- | --- | --- | --- |
| 1 · P0 | [Start the selected workflow in Codex #280](https://github.com/Reality-Rode/core/issues/280) | Reproduce a same-role switch and a same-workflow retry. | The mismatch is refused without changing the assignment. Verify step zero, the existing feature and approved paths on a fresh admission and on resume. |
| 2 · P0 | [Approve a described action #282](https://github.com/Reality-Rode/core/issues/282) | Check which approval replies each supported host can authenticate. | Verify an explicit choice and a readable fallback. Denial, changed arguments, quoted answers and replays must leave the action blocked. |
| 3 · P0 | [Plan a local workflow in Studio #281](https://github.com/Reality-Rode/core/issues/281) | Exercise both modes with and without an operator credential. | A local selection shows the published steps and start instructions. Managed actions still require operator authorization. |
| 4 · P0 | [Audit provider parity #162](https://github.com/Reality-Rode/core/issues/162) | Start with Codex admission, role changes, helper sessions, permission checks and recording. | Report each host version and test result. File a separate issue for every confirmed gap that needs a fix. |
| 5 · P1 | [Verify provider recovery #97](https://github.com/Reality-Rode/core/issues/97) | Check Codex cancellation, failed connections and retry first. Use approved synthetic inputs and bounded spend for live checks. | Confirm that the draft remains recoverable and publication still requires owner review. |
| 6 · P1 | [Protect live records #128](https://github.com/Reality-Rode/core/issues/128) | Keep the backup and restore rehearsal in the release checks. | Verify that retiring a worktree preserves the records and links for the other sessions. |

### Next measurements

Keep the [attribution](https://github.com/Reality-Rode/core/issues/83), [isolation](https://github.com/Reality-Rode/core/issues/87) and [review capture](https://github.com/Reality-Rode/core/issues/88) regressions in the release checks. Verify changes to [role tags](https://github.com/Reality-Rode/core/issues/45) with the browser smoke test. Continue the following studies after the blocking Codex regressions have passed.

| Order | Work | When to start | What closes the issue |
| --- | --- | --- | --- |
| 1 · P1 | [20-request review baseline #89](https://github.com/Reality-Rode/core/issues/89) (1) | [Private reconciliation](review-baseline.md#what-the-pilot-established) checked exact receipts against the fixed window and dashboard. | Obtain owner approval before sharing aggregate results. [#95](https://github.com/Reality-Rode/core/issues/95) still needs independent incidents with a matching failure mechanism, criterion and fixture version. |
| 2 · P1 | [Startup behavior #92](https://github.com/Reality-Rode/core/issues/92) (3) | The [offline comparison](plans/startup-benchmark-plan.md#freeze-and-score-paired-attempts) retained 30/30 excerpts and reduced mean reference tokens by 30.4%. Keep the current renderer. | Freeze independent private cases and approve 16 model attempts. Only a qualifying finalist advances to 72 more. Independently reproduce the decision from observed actions, files, handoffs and costs. |
| 3 · P1 | Compare [Engineering and Game Dev Studio](plans/studio-benchmarks.md#proposed-decision-rule) (4–6) | Prepare blind review and live controls in parallel. Freeze one startup configuration for both teams. | Run six tickets × two organizations × three attempts. Report all 36 outcomes, technical passes, player observations, blind acceptance, cost and director time. Apply the decision rule below. |
| 4 · P1 | [Dashboard first load #212](https://github.com/Reality-Rode/core/issues/212) | Run the [offline server benchmark](../scripts/dashboard_load_timing.py) before comparing changes to report generation. | Measure time to usable navigation and data on desktop, LAN and signed-in phone. Compare paging with other options for each list. |

## Recently delivered

Verified on Core `main` through [#77](https://github.com/Reality-Rode/core/pull/77) on 2026-12-30 UTC. A merge establishes what the repository contains. A pilot needs its own results.

- [x] **Guides.** Studio can [import reference material and publish Guides](guides.md). Agents receive relevant steps or excerpts from published team Guides.
- [x] **Studio setup and ownership.** [Guided team setup #56](https://github.com/Reality-Rode/core/pull/56), [policy revision and sharing #68](https://github.com/Reality-Rode/core/pull/68), [teams without workflows #69](https://github.com/Reality-Rode/core/pull/69) and [Organization Manager #70](https://github.com/Reality-Rode/core/pull/70) are available. The built-in manager works across Studio organizations without occupying a delivery step. Role tag editing remains separate.
- [x] **Operator controls.** [Folder requests #63](https://github.com/Reality-Rode/core/pull/63), [Watchdog recovery #64](https://github.com/Reality-Rode/core/pull/64) and [proposal blockers and managed run recovery #66](https://github.com/Reality-Rode/core/pull/66) are in place. The [floating shield #71](https://github.com/Reality-Rode/core/pull/71) and [filtering and individual dismissal #74](https://github.com/Reality-Rode/core/pull/74) are joined by [bulk dismissal and undo #76](https://github.com/Reality-Rode/core/pull/76).
- [x] **Review evidence.** [Decision receipts #50](https://github.com/Reality-Rode/core/pull/50), [pass-back reporting #51](https://github.com/Reality-Rode/core/pull/51), [managed reviews #52](https://github.com/Reality-Rode/core/pull/52), [replay cases #53](https://github.com/Reality-Rode/core/pull/53) and [paired trials #54](https://github.com/Reality-Rode/core/pull/54) support the baseline above.
- [x] **Connections and portability.** Studio supports [provider switching #59](https://github.com/Reality-Rode/core/pull/59) and [manual Claude replies #61](https://github.com/Reality-Rode/core/pull/61). Owners can transfer [teams and workflows #60](https://github.com/Reality-Rode/core/pull/60) and [organizations #62](https://github.com/Reality-Rode/core/pull/62). Marketplace qualification remains open.
- [x] **Dashboard and onboarding.** [Project instructions #47](https://github.com/Reality-Rode/core/pull/47), [project environments #48](https://github.com/Reality-Rode/core/pull/48), [navigation #49](https://github.com/Reality-Rode/core/pull/49), [proposal loading #55](https://github.com/Reality-Rode/core/pull/55), [telemetry #57](https://github.com/Reality-Rode/core/pull/57), [publication safeguards #58](https://github.com/Reality-Rode/core/pull/58) and [dashboard updates #67](https://github.com/Reality-Rode/core/pull/67) have shipped to main.

## How to verify the next assignments

- **Attribution and isolation.** Start with the [outcome checks](metrics.md#reproduce-the-integrity-checks), [folder access tests](../packages/pipeline/tests/test_folder_access.py) and [trace isolation tests](../packages/runtime/tests/test_trace_isolation.py). Record which negative controls already pass before adding missing cases. Run each case against both the original and changed revision.
- **Review baseline.** Keep the private assignment log separate from the report under test. An unregistered assignment must still appear in the reconciliation.
- **Role tags.** Follow the acceptance steps in [#45](https://github.com/Reality-Rode/core/issues/45) in two organizations. Check cancellation, promotion and reload, including removing the final tag.
- **Trials.** Freeze cases, model settings and budgets before starting. Record exclusions and failed attempts. Keep the startup study separate from the studio comparison.

## After the first trials

1. **Reliability and provider coverage.** Verify live draft, cancellation and recovery with each [supported connection](studio-connections.md) on approved synthetic inputs. Evaluate xAI and OpenCode for Studio drafting after defining equivalent permission, model selection and failure checks.
2. **Owner controls.** Verify deduplication after an interrupted delivery before external publication. Test Shadowing on unseen decisions, rollback of approved changes and consent for creative examples. Keep collaborative execution gated on messaging and review checks.
3. **Expansion.** Rehearse pack transfer with a second owner and validate a non-code project before commercial distribution. Restricted deployments need a separate security and privacy review.

## Order of operations

Keep milestone numbers stable so existing plans and issues still point to the same work. For new assignments use the [ranked queue](#next-assignments). Protect data and credentials from the first trial onward.

| Milestone | Implemented | Evidence still needed |
| --- | --- | --- |
| 1 · [Outcome integrity](metrics.md#reproduce-the-integrity-checks) | [Independent verification #96](https://github.com/Reality-Rode/core/issues/96) checks writer, input, revision and attempt. The [seven-job export](outcome-integrity.md) shows one verified, one failed, four pending and one missing. [Edit attribution](https://github.com/Reality-Rode/core/issues/83) separates verified external changes from unexplained changes. | Reconcile ambiguous edits with independent evidence in the review baseline. Verify writer isolation and protected storage before unattended use. |
| 2 · [Organization isolation](plans/organization-runtime.md#confidentiality-across-organizations) | [Supervised inputs](plans/workflow-v2.md#supervised-project-inputs) are scoped to organization, repository and assignment. A synthetic [worker boundary](plans/organization-runtime.md#worker-boundary) separates identities, mediates a credential and blocks the network ([#106](https://github.com/Reality-Rode/core/issues/106)). [Dashboard timing #212](https://github.com/Reality-Rode/core/issues/212) checks separate results for two synthetic organizations. | Get an independent security review, then reach a model service through a limited gateway, before unattended use. |
| 3 · [Startup efficiency](plans/startup-benchmark-plan.md) | [Paired scoring #92](https://github.com/Reality-Rode/core/issues/92) covers missing evidence, safety failures and repeat outcomes. The offline replay passed 8/8 cases per rendering. | Measure actual role adherence, cold and resumed startup, extra reads and whole-task costs before changing rendering. |
| 4 · [Game Dev Studio](plans/game-dev-studio.md) | Supervised seven-role CLI pilot complete. A [fresh local workflow in Codex](local-workflows.md) starts at the first step with the selected feature. See [#280](https://github.com/Reality-Rode/core/issues/280). | Keep the handoff and routing checks passing as roles change. |
| 5 · [Unity playtesting](plans/game-dev-studio.md#unity-first-common-evidence-format) | Win64 replay and [blind cue rehearsal](plans/game-dev-studio.md#rehearse-the-visual-controls-before-comparing-teams) ([#93](https://github.com/Reality-Rode/core/issues/93)). | Repeat on agreed hardware, validate holdouts, observe players and freeze the study before comparison. |
| 6 · [Visual evaluation](plans/studio-benchmarks.md) | Freeze, receipt, blind review and scoring tools. | Reviewer holdouts, live controls and the 36-attempt comparison. |
| 7 · [Recovery](managed-run-recovery.md) | Cancellation, recovery and [restart checks](plans/workflow-v2.md#recover-an-interrupted-run). | [Synthetic receiver checks #98](https://github.com/Reality-Rode/core/issues/98) show one effect after a crash, a repeat or concurrent retries. Repeat them with a real receiver before external publication. |
| 8 · [Creative memory](plans/game-dev-studio.md#save-a-reviewed-example) | Owners can save and withdraw reviewed examples. [Synthetic checks #99](https://github.com/Reality-Rode/core/issues/99) cover the named owner's permission for each pair, two projects, withdrawal after restart and [retrieval](plans/game-dev-studio.md#save-a-reviewed-example). | Have an independent person score retrieval on unseen examples before automated use. |
| 9 · [Approvals](plans/action-approvals.md) | Independent supervised playtest and art review queues. A [synthetic rehearsal](plans/action-approvals.md#verification-and-limits) shows that refused requests have no effect and an interrupted delivery has one ([#107](https://github.com/Reality-Rode/core/issues/107)). [Codex action approvals](codex-approvals.md) identify the operation, scope and duration. See [#282](https://github.com/Reality-Rode/core/issues/282). | Verify unattended use after [#98](https://github.com/Reality-Rode/core/issues/98) and [#106](https://github.com/Reality-Rode/core/issues/106). Keep external actions disabled. |
| 10 · [Shadowing](plans/shadowing.md) | Studio interviews feed reviewed role and policy examples. A [replay](plans/shadowing.md#test-a-revision-on-unseen-decisions) compares versions on sealed decisions and restores the earlier one through review. Synthetic decisions verify it ([#103](https://github.com/Reality-Rode/core/issues/103)). | Replay one interview against decisions a studio director labeled beforehand. |
| 11 · [Organization authoring](ui-spec.md#organization-and-workflow-maps) | Team maps, [run overlays](ui-spec.md#following-a-run), [visual editing](ui-spec.md#editing-a-workflow) and [Organization Manager](organization-manager.md). Regression tests cover approval, mapped admission and denial for another team. Disposable teams verify workflow and role assignment with unrelated active work, dependent session and managed run cancellation, and assignment after reload ([#79](https://github.com/Reality-Rode/core/issues/79)). [Role tags](ui-spec.md#editing-role-tags) are searchable after promotion within their organization ([#45](https://github.com/Reality-Rode/core/issues/45)). An offline rehearsal enforces message permissions and binds each studio review to the accepted work and its own evidence ([#102](https://github.com/Reality-Rode/core/issues/102)). The [team planner](../dashboard/src/lib/workflowPlanner.ts) separates local workflow guidance from managed previews. See [#281](https://github.com/Reality-Rode/core/issues/281). | Add live messaging peers, then complete one supervised live run of the collaborative example before removing its preview flag. |
| 12 · [Portability](plans/portability.md) | Six synthetic controls and single or paired project rehearsals. | Results from another team’s original scene and an independently owned non-code project. |
| 13 · [Restricted deployments](plans/organization-runtime.md#confidentiality-across-organizations) | Requirements documented. | Demonstrate isolation and offline recovery with synthetic records. Complete a separate privacy, security and operational review before clinical use. |
| 14 · Marketplace | [Organization packs](organization-packs.md) support local transfer. A synthetic [rehearsal](organization-packs.md#rehearse-a-transfer-with-another-owner) between two separate installations covers renamed definitions, refusals and rollback ([#104](https://github.com/Reality-Rode/core/issues/104)). | Repeat the rehearsal with a second owner and record both assessments. Verify provenance, repeatable results, reviewed updates, privacy and external demand. |

## First release decision

Keep RealityRode Engineering (`default`) as the baseline. Give both organizations the same scene, brief and budget. Require complete evidence and at least as many technical passes. Adopt the specialist team only if it delivers more accepted changes without increasing director time, or the same positive number with at least 20% less director time against a positive time baseline. Keep Engineering on a tie. Report failures and missing evidence alongside successes.

## Delivered foundations

| Order | Milestone | Reference | Status |
| --- | --- | --- | --- |
| 0 | Foundations, Knowledge Stack, Eval Harness, Metrics, Closed Loop (Waves 0–5) | [`docs/product-roadmap.md`](./product-roadmap.md) | Done |
| 1 | Role-gated session hook, context-based role suggestions, 7 delivery roles, 6 policies, eval auto-wiring | PRs #1–#3 | Merged |
| 2 | Dashboard UX polish, session git enforcement, bounded rework, Traces revamp (Sessions + Similar Groups) | PRs #4–#6 | Merged |
| 3 | Hardening, live telemetry redaction (`redaction.py`), and closed-loop harvesting | [PR #7](https://github.com/Reality-Rode/core/pull/7) | Merged |
| 4 | Dashboard Authoring Studio (`/studio`), proposal-first staging, swappable platform-agnostic drafter adapters, dynamic workflow loading | [PR #8](https://github.com/Reality-Rode/core/pull/8) | Merged |
| 5 | Provider-aware role hints, watchdog, usage handling and workflow economics | [Watchdog](https://github.com/Reality-Rode/core/pull/15), [telemetry](https://github.com/Reality-Rode/core/pull/18) | Merged |
| 6 | Organization creation, selection and scoped dashboard | [PR #20](https://github.com/Reality-Rode/core/pull/20) | Merged |

## Documentation directory

Use the [organization model](plans/multi-organization-architecture.md), [path-aware edits](plans/path-aware-edits.md) and [scoped generalist plan](plans/generalist-role.md) when assigning work across teams. Use the [experiment loop](./experiment-loop.md) for controlled injection experiments and [reviewed routing](./reviewed-routing.md) for bounded artifacts with a trusted checker.

### Reference & Historical Docs (`docs/`)
- [`docs/product-roadmap.md`](./product-roadmap.md) — Historical Waves 0–5 and original decisions.
- [`docs/architecture.md`](./architecture.md) — Core package architecture and data flow.
- [`docs/injection-benchmark.md`](./injection-benchmark.md) — Role/policy injection benchmark tiers and scoring.
- [`docs/experiment-loop.md`](./experiment-loop.md) — Autonomous hypothesis/experiment loop and holdout governance.
- [`docs/metrics.md`](./metrics.md) — Primary/secondary metrics and eval-to-production correlation definitions.
- [`docs/baselines.md`](./baselines.md) — Aspirational SLOs vs. CI gate floors.
- [`docs/ui-spec.md`](./ui-spec.md) — Current dashboard routes and proposed review surfaces.

## Game Dev Studio progress

Milestone 4 has an isolated game-dev-studio organization template, target-repository binding, seven-role handoffs, scope/Git checked turn recording and bounded QA/reviewer rework to the producer. The default organization remains available. The latest CLI pilot blocked all seven premature handoffs, advanced on seven explicit passing records, covered 23 routing cases and reported 117/117 evals. Milestone 5 repeated the Unity 6000.4.11f1 Win64 build and 360-frame gap and wall replay at 30 and 60 fps. All three graphical rehearsals caught the inverted cue. The last also rejected swapped timing rows. A blinded AI reviewer distinguished the controls. Frame pacing varied under load. Representative performance and independent human play remain open in [#93](https://github.com/Reality-Rode/core/issues/93). Milestone 6 has a local freeze, receipt, blind-review and scoring workflow. Its eight default Evals controls cover offline validator behavior only. The 36-attempt pilot, validation of private holdouts, remaining live controls, player observations and director decisions remain pending.

## Managed workflow adoption

The existing unversioned `feature-delivery` workflow remains the legacy default. Managed version 2 delivery is opt-in through the sibling `feature-delivery-v2` definition; users preview the selected workflow before starting a run. Skill invocation, plain-language requests that select the managed workflow, and direct CLI calls use the same controller preview and run gates. The skill documents controller operations without copying role or policy definitions. Formal managed rejections follow the exact submission's author and create a fresh attempt; manual role switching does not route managed work. Keep the template and repository definitions in parity. The [visual builder](ui-spec.md#editing-a-workflow) edits definitions. Running one still requires local rollout and authorization.
