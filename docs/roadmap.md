# RealityRode roadmap

**This is the current order of work.** RealityRode should let an owner teach an organization how to work, limit its authority and verify the result. We will test that promise on our own projects first.

Keep **RealityRode Engineering** (`default`) as the permanent software team and comparison point. Make **[Game Dev Studio](./plans/game-dev-studio.md)** the first specialized organization. Both teams start from the same scene and brief. The director should receive a playable build, evidence of what changed and a short list of decisions that still require judgment.

For managed team runs, see [how to select a team and authorize project references](managed-project-reads.md).

## Order of operations

These are priorities for delivery. The [architecture](./architecture.md) describes what exists today. Protect data and credentials from the first trial onward. A later deployment milestone never grants permission to use sensitive data early.

| Priority | Work | Evidence needed to advance |
| --- | --- | --- |
| 1 | [Outcome verification and benchmark integrity](./plans/organization-runtime.md#evidence-before-automation) | A stale build, a no-op claiming success and a job that never started are distinguishable. Unknown outcomes stay visible. |
| 2 | [Organizational isolation and runtime permissions](./plans/organization-runtime.md#confidentiality-across-organizations) | Two projects with identical paths cannot read each other’s assets, logs or credentials. Revocations take effect before execution. |
| 3 | [Startup efficiency and behavioral adherence](./plans/startup-benchmark-plan.md) | Replay paired cases through real admission, check actions and workflow state, then optimize tokens among safe variants. |
| 4 | [Game Dev Studio organization](./plans/game-dev-studio.md) | Supervised seven-stage CLI handoff and routing coverage are implemented. |
| 5 | [Unity integration and automated playtesting](./plans/game-dev-studio.md#unity-first-common-evidence-format) | A clean committed checkout builds a Win64 candidate with Unity 6000.4.11f1. Four scripted gap and wall trials at 30 and 60 fps produced 360 revision-bound frames. Visual quality, representative performance and blind acceptance remain unverified. |
| 6 | [Visual and multimodal evaluation](./plans/studio-benchmarks.md) | Run the frozen 36-attempt comparison after reviewer holdouts and live controls are ready. Report technical results, player observations, blind acceptance, cost and review time. |
| 7 | [Durable workflows, delegation and recovery](./plans/organization-runtime.md#a-job-from-request-to-verified-result) | The [operator recovery guide](./plans/workflow-v2.md#recover-an-interrupted-run) covers interrupted dispatch, exact rework and uncertain delivery. Four offline tests exercise restart behavior. Verify receiver deduplication before enabling external publication. |
| 8 | [Creative decision memory](./plans/game-dev-studio.md#creative-decision-memory) | An operator can [save and withdraw a reviewed pair](./plans/game-dev-studio.md#save-a-reviewed-example). Test project isolation and withdrawal with synthetic examples. Validate owner consent and retrieval quality before any automated use. |
| 9 | [Human approvals and progressive autonomy](./plans/action-approvals.md) | Supervised playtest and art review queues have independent modes, limits and approvals. Verify that revised artifacts and revoked requests stay blocked. External actions remain disabled. |
| 10 | [Business knowledge onboarding with Shadowing](./plans/shadowing.md) | Turn owner decisions into reviewed role and policy examples in Studio. Next, compare decisions on unseen cases and support replay and rollback of approved revisions. |
| 11 | [Workflow visualization and organization authoring](./ui-spec.md#organization-and-workflow-maps) | P11A and P11B group roles and workflows into teams and distinguish handoffs from message permissions. Engineering shows selective messaging. Game Dev Studio previews all seven roles communicating. P11C [overlays recorded progress](./ui-spec.md#following-a-run), retries, pauses and directional message counts on the maps. P11D [edits managed workflows visually](./ui-spec.md#editing-a-workflow) and validates proposals with the same definition checks used to start a run. Require studio-specific review checks and live messaging support before enabling the collaborative example for execution. |
| 12 | [Cross-industry organization validation](./plans/portability.md) | P12A runs six synthetic controls. P12B can rehearse a single project and compare two owner-authorized snapshots with separate replay evidence. Still needed are results from another team’s original scene and a separately owned non-code test project. |
| 13 | [Restricted local deployments and healthcare readiness](./plans/organization-runtime.md#confidentiality-across-organizations) | Demonstrate isolation and offline recovery with synthetic records. Complete a separate privacy, security and operational review before clinical use. |
| 14 | Commercial organization marketplace | Provide versioned packs with provenance, repeatable benchmark evidence, reviewed updates and no private customer data. Verify demand beyond our team. |

## First release decision

**Priority 1 progress.** The [supervised outcome checks](./metrics.md#reproduce-the-integrity-checks) exercise a fresh write, a false success, a stale build and a missing run. Overview separates recorded passes from independently labeled jobs. Intake, observations and owner decisions still rely on trusted local writers.

**Priority 2 progress.** [Supervised input delivery](./plans/workflow-v2.md#supervised-project-inputs) isolates operator-staged text by organization, repository and assignment. Managed delivery checks for revocation after claiming queued work, including retries. Local trace callbacks are scoped to one sink. Continue testing with synthetic data. Separate worker identities, protected evidence writers, credential mediation and enforced network isolation remain prerequisites for unattended use.

**Priority 3 progress.** The [offline startup screen](./plans/startup-benchmark-plan.md#reproduce-the-offline-screen) now checks real admission, mandatory rule text and scripted workflow transitions. Compare reference token counts separately for cold starts and resumed handoffs. Keep the current renderer until fresh model trials verify behavior.

Start with a supervised pilot. Use manual approvals and bounded rework until automated recovery and delegation have passed their own checks. The [studio comparison](./plans/studio-benchmarks.md#proposed-decision-rule) uses **6 tickets × 2 organizations × 3 attempts = 36 attempts**. Keep the simpler team unless specialization earns its coordination cost. A passing studio experiment does not certify a second industry.

## Where earlier work fits

- **Foundations (1–3).** Extend the [organization resolver and template model](./plans/multi-organization-architecture.md). Keep the existing watchdog. Apply budget limits, scoped secrets, project restrictions and checks on unexpected instructions together with [path-aware documentation edits](./plans/path-aware-edits.md).
- **Pilot (4–6).** Test one organization template before selling packs. Bring scenario replay and comparison into the research workflow. Keep the engine adapter replaceable.
- **Owner controls (7–11).** Evaluate the [scoped generalist](./plans/generalist-role.md) separately from specialist routing. Start mobile support with approvals and exceptions. Build structured Studio forms, reviewed provider setup and visual workflow editing around the same rules.
- **Expansion (12–14).** Use new domains to expose assumptions about Git, builds and creative approval. Require evidence for each deployment and pack.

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

The queue links to the active plans. Use the [experiment loop](./experiment-loop.md) for controlled injection experiments and [reviewed routing](./reviewed-routing.md) for bounded artifacts with a trusted checker.

### Reference & Historical Docs (`docs/`)
- [`docs/product-roadmap.md`](./product-roadmap.md) — Historical Waves 0–5 and original decisions.
- [`docs/architecture.md`](./architecture.md) — Core package architecture and data flow.
- [`docs/injection-benchmark.md`](./injection-benchmark.md) — Role/policy injection benchmark tiers and scoring.
- [`docs/experiment-loop.md`](./experiment-loop.md) — Autonomous hypothesis/experiment loop and holdout governance.
- [`docs/metrics.md`](./metrics.md) — Primary/secondary metrics and eval-to-production correlation definitions.
- [`docs/baselines.md`](./baselines.md) — Aspirational SLOs vs. CI gate floors.
- [`docs/ui-spec.md`](./ui-spec.md) — Current dashboard routes and proposed review surfaces.

## Game Dev Studio progress

Priority 4 has an isolated game-dev-studio organization template, target-repository binding, seven-role handoffs, scope/Git checked turn recording and bounded QA/reviewer rework to the producer. The default organization remains available. The latest CLI pilot blocked all seven premature handoffs, advanced on seven explicit passing records, covered 23 routing cases and reported 117/117 evals. Priority 5 now has a supervised Unity 6000.4.11f1 Win64 build and replay. Four scripted trials covered gap and wall lanes at 30 and 60 fps for 360 frames bound to the exact revision. This does not establish blind acceptance, visual quality or representative performance. Priority 6 has a local freeze, receipt, blind-review and scoring workflow. Its eight default Evals controls cover offline validator behavior only. The 36-attempt pilot, reviewer holdouts, live controls, player observations and director decisions remain pending.

## Managed workflow adoption

The existing unversioned `feature-delivery` workflow remains the legacy default. Managed version 2 delivery is opt-in through the sibling `feature-delivery-v2` definition; users preview the selected workflow before starting a run. Skill invocation, plain-language requests that select the managed workflow, and direct CLI calls use the same controller preview and run gates. The skill documents controller operations without copying role or policy definitions. Formal managed rejections follow the exact submission's author and create a fresh attempt; manual role switching does not route managed work. Keep the template and repository definitions in parity. This adoption step precedes the separately queued visual workflow builder.
