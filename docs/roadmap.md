# RealityRode Roadmap & Order of Operations

This document is the top-level directory and execution order for RealityRode. Detailed architecture specs and multi-phase implementation plans live under [`docs/plans/`](./plans/).

## Four-Layer Stack Vision

1. **Policies** *(lowest layer)* — Granular, context-enforced rules and mandatory base guardrails (secrets hygiene, destructive ops, token-spend limits, prompt-injection prevention).
2. **Roles** — Broad rules of engagement, allowed tags, forbidden actions, and output contracts that agents assume.
3. **Workflows** — Ordered sequences that sew roles, rework loops, and completion hooks together.
4. **Organizations** *(top layer)* — Self-contained structures grouping workflows, roles, policies, benchmarks, research, and traces so users can clone from templates (for example, a Game Dev Studio replacing generic `role-implementer` with specialized game engine, UI/UX, and 3D artist roles) and switch cleanly between orgs.

---

## Order of Operations

### Completed (Merged on `main`)

| Order | Milestone | Reference | Status |
| --- | --- | --- | --- |
| 0 | Foundations, Knowledge Stack, Eval Harness, Metrics, Closed Loop (Waves 0–5) | [`docs/product-roadmap.md`](./product-roadmap.md) | Done |
| 1 | Role-gated session hook, context-based role suggestions, 7 delivery roles, 6 policies, eval auto-wiring | PRs #1–#3 | Merged |
| 2 | Dashboard UX polish, session git enforcement, bounded rework, Traces revamp (Sessions + Similar Groups) | PRs #4–#6 | Merged |
| 3 | Hardening, live telemetry redaction (`redaction.py`), and closed-loop harvesting | [PR #7](https://github.com/Reality-Rode/core/pull/7) | Merged |
| 4 | Dashboard Authoring Studio (`/studio`), proposal-first staging, swappable platform-agnostic drafter adapters, dynamic workflow loading | [PR #8](https://github.com/Reality-Rode/core/pull/8) | Merged |

### Next in Line (Queued Execution Order)

| Priority | Initiative | Plan / Spec | Scope Summary |
| --- | --- | --- | --- |
| **1 (Next)** | **Multi-Organization Architecture (Phases 1–4)** | [`docs/plans/multi-organization-architecture.md`](./plans/multi-organization-architecture.md) | Copy-on-create standalone orgs (`orgs/<org-id>/`), `org.yaml` manifest, repo-root `default` compatibility, per-org target code repo support, isolated traces/evals/benchmarks, Dashboard org switcher & New Org wizard, mandatory base policies, and reviewed template sync. |
| **2** | **Context & Token-Runaway Watchdog Role (`role-monitor`)** | *Planned (`docs/plans/`)* | Dedicated low-reasoning watchdog role (e.g., `openai/gpt-6-luna#low`) wired into workflows to catch token runaway, ballooning context windows (>100k–150k tokens or inherited parent history), repeated tool calls, and circular file edits before expensive turns burn quota. Uses deterministic hard-threshold hooks first, runs on a cadence (every 5–10 turns or threshold breach), and consumes only compact telemetry summaries (tool names, file paths, exit codes, token counts—never full transcripts), paired with runaway-detection benchmarks and configurable per-role thresholds (e.g., separate token and API fan-out limits for implementer vs. coordinator/reviewer roles). |
| **3** | **Authoring Studio v2: Structured Form Editor & In-UI Agent Provider Setup** | *Planned (`docs/plans/`)* | Translate policy, role, and workflow Markdown documents into structured form inputs (frontmatter fields, rules, forbidden actions, triggers) with a side-by-side/toggleable raw Markdown editor, paired in the same feature with an in-UI Provider Setup flow so users can hook up and test real agent providers (CLI such as OpenCode/Claude/Codex, OpenAI-compatible/OpenRouter endpoints, or Webhooks) for **Draft with Agent** beyond the default offline `mock` agent. |
| **4** | **Collaborative Dashboard Research Tab** | *Planned (`docs/plans/`)* | Core user-facing improvement engine: a dedicated Research tab in the Dashboard that targets any **workflow**, **role**, or **policy** to propose and run benchmarks, evals, traces, and improvement experiments. Collaborative by design so users can co-author test scenarios with the agent and every scenario makes what is being tested transparent and obvious. |
| **5** | **Mandatory Base Guardrails (Token Budgets & Prompt-Injection Prevention)** | *Planned (`docs/plans/`)* | Safe-by-default base policies enforced across all orgs for everyday users: token-spend/overspending caps wired into dashboard budget controls, plus built-in prompt-injection prevention policies and evals. |
| **6** | **Per-Role Secret Access Control & Runtime Secret-Scoping** | *Planned (`docs/plans/`)* | Move beyond output scrubbing (`redaction.py`) to runtime enforcement: declare allowed/denied secret scopes and per-role redaction rules in role frontmatter so specific agents can or cannot access designated secrets and data. |
| **7** | **External Context & Shadow-Document Discovery (Research)** | *Planned (`docs/plans/`)* | Research and build visibility into external documents loaded into an agent's context outside RealityRode (e.g., repo-level `AGENTS.md`, `CLAUDE.md`, `.cursorrules`, tool/MCP prompts, or stale instruction remnants) and surface them to the user so harmful, conflicting, or unintended context imports cannot sneak in unnoticed. |
| **8** | **Project-Scoped Policies & Roles** | *Planned (`docs/plans/`)* | Allow policies and roles to be scoped to a specific target repository or project within an organization alongside org-wide defaults. |
| **9** | **Mobile-Responsive Dashboard View** | *Planned (`docs/plans/`)* | Responsive phone/narrow-viewport layout with a collapsible navigation drawer so the sidebar no longer clips on mobile screens. |
| **10** | **Visual Drag-and-Drop Workflow Tree Builder** | *Planned (`docs/plans/`)* | Create and edit workflows visually as a drag-and-drop tree/graph instead of linear YAML only—for example, placing `Coordinator` as the root branching to all workers, or wiring direct branches between `Implementer` and `Reviewer`/`Security Reviewer` (or between roles in non-technical small-business orgs) to define allowed communication paths, handoffs, and rework loops. |
| **11 (Future)** | **Verified Industry Organization Packs** | *Planned (`docs/plans/`)* | Once user adoption grows, aggregate anonymized, benchmark-validated best practices on what improves agent accuracy and package them as versioned, verified, subscription-based industry organizations. |
| **12** | **Path-aware documentation edits** | [Plan](./plans/path-aware-edits.md) | Allow assigned prose edits while protecting agent instructions, policies and workflow inputs. |
| **13** | **Startup cost and adherence benchmark** | [Plan](./plans/startup-benchmark-plan.md) | Compare rendered startup tokens against correct routing, policy enforcement and observed workflow behavior. |
| **14** | **Scoped generalist for one-off requests** | [Plan](./plans/generalist-role.md) | Handle mixed research and documentation tasks within explicit scope. Gate automatic routing on the preceding checks. |

---

## Documentation Directory

### Architecture & Implementation Plans (`docs/plans/`)
- [`docs/plans/multi-organization-architecture.md`](./plans/multi-organization-architecture.md) — Full architecture, coupling audit, schema, isolation design, dashboard UX, and 4-phase implementation plan for multi-organization support.
- [Path-aware documentation edits](./plans/path-aware-edits.md) — Allow assigned prose edits while protecting agent instructions, policies and workflow inputs.
- [Startup cost and adherence benchmark](./plans/startup-benchmark-plan.md) — Compare rendered startup tokens against correct routing, policy enforcement and observed workflow behavior.
- [Scoped generalist for one-off requests](./plans/generalist-role.md) — Handle mixed research and documentation tasks within explicit scope. Gate automatic routing on the preceding checks.

### Reference & Historical Docs (`docs/`)
- [`docs/product-roadmap.md`](./product-roadmap.md) — Historical Waves 0–5 product build log and UI JSON contract.
- [`docs/architecture.md`](./architecture.md) — Core package architecture and data flow.
- [`docs/injection-benchmark.md`](./injection-benchmark.md) — Role/policy injection benchmark tiers and scoring.
- [`docs/experiment-loop.md`](./experiment-loop.md) — Autonomous hypothesis/experiment loop and holdout governance.
- [`docs/metrics.md`](./metrics.md) — Primary/secondary metrics and eval-to-production correlation definitions.
- [`docs/baselines.md`](./baselines.md) — Aspirational SLOs vs. CI gate floors.
- [`docs/ui-spec.md`](./ui-spec.md) — Dashboard screen specifications.
