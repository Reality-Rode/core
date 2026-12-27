# Multi-Organization Architecture & Implementation Plan

**Status:** Approved for planning (Next in line after [PR #7](https://github.com/Reality-Rode/core/pull/7) and [PR #8](https://github.com/Reality-Rode/core/pull/8))  
**Baseline inspected:** `feat/dashboard-authoring` @ `b6c4bbc6`  
**Owner:** RealityRode

---

## 1. Vision & Goals

RealityRode is organized as a four-layer stack:

1. **Policies** — Granular rules enforced case-by-case based on context, anchored by safe-by-default mandatory base guardrails.
2. **Roles** — Broad rules of engagement, permissions, forbidden actions, and output contracts for agents.
3. **Workflows** — Ordered graphs sewing roles, rework loops, and completion hooks together.
4. **Organizations** — Top-level containers grouping workflows, roles, policies, benchmarks/evals, research, and traces.

Users should be able to:
- Run multiple organizations side-by-side and switch cleanly between them in the CLI, MCP servers, external harnesses (e.g., OpenCode, Grok Bot), and Dashboard.
- Create a new organization from a **base template** (copying starter roles like planner, researcher, implementer, and coordinator/organizer), then freely customize or delete roles—for example, cloning the software-dev template into a **Game Dev Studio** org that deletes `role-implementer` and replaces it with `role-game-engine-implementer`, `role-game-uiux-implementer`, and `role-3d-artist-implementer`.
- Point an organization at its own target project repository on disk (e.g., a game repo separate from `Reality-Rode/core`).
- Continuously improve each organization's agents via isolated **benchmarks, research, traces, and Studio proposals** without cross-contaminating other organizations.
- Build on a clean, versioned, benchmark-backed bundle format (`org.yaml` + knowledge + evals) that naturally evolves into **verified, exportable/sellable industry organization packs** in the future.

---

## 2. Locked Architectural Decisions

1. **Storage model — Copy-on-create standalone orgs + opt-in pinned shared policies & reviewed template sync:** Each org owns its own `knowledge/`, `evals/`, `data/`, `traces/`, and `research/` under `orgs/<org-id>/`. Deleting a starter role like `role-implementer` removes only that org's file and rewrites its workflows/evals—no live inheritance tombstones and zero cross-org blast radius.
2. **Default org location — Keep repo root as `default`:** Existing root `knowledge/`, `evals/`, and `data/` remain the `default` software-dev organization for zero breakage across existing scripts, tests, and worktrees.
3. **Target code repository per org — Supported via `org.yaml`:** Each organization can optionally specify a `target_repo` path on disk (e.g., `D:\projects\my-game`) so git enforcement, worktree checks, and changelist hooks operate against that org's project repo while RealityRode's engine stays in the code root.
4. **Mandatory base policies — Enforced by default with explicit override confirmation:** Core security policies (`policy-secrets`, `policy-destructive-ops`, and future base guardrails like token-spend caps and prompt-injection prevention) are mandatory by default across all orgs; weakening or overriding them requires explicit confirmation, mirroring the anti-weakening guardrails already in `pipeline.authoring`.
5. **Template updates — Manual, reviewed three-way proposals only:** Base template updates generate three-way diff proposals staged under `orgs/<org-id>/knowledge/proposals/` and never silently overwrite local customizations or resurrect roles recorded in `excluded_ids`.
6. **Runtime data hygiene — Gitignored per org:** Definitions (`org.yaml`, `knowledge/`, `evals/`) are versioned in git; runtime `data/` and `traces/` stay gitignored per org.
7. **Dashboard UX — One active org at a time:** The dashboard scopes all views to the currently selected org via a shell org switcher (`/o/:orgId/...`) to keep metrics, traces, and evals strictly isolated.

---

## 3. On-Disk Layout & `org.yaml` Schema

### Directory Structure

```text
core/
├── knowledge/                          # Legacy `default` org knowledge (backward-compatible)
├── evals/                              # Frozen 67-case engine-regression suite + `default` org evals
├── templates/
│   └── base-software-dev/
│       ├── template.yaml               # Template metadata, version, selectable starter bundles
│       ├── knowledge/                  # Starter policies, roles, workflows
│       └── evals/                      # Starter role & injection eval cases
├── shared/
│   └── policies/
│       └── <policy-id>/
│           └── <version>.md            # Versioned mandatory & opt-in shared base policies
└── orgs/
    └── <org-id>/
        ├── org.yaml                    # Organization manifest & provenance
        ├── knowledge/                  # Org-owned policies, roles, workflows, proposals/
        ├── evals/                      # Org-owned injection & role evals
        ├── research/                   # Org-scoped research notes & experiment logs
        ├── data/                       # (gitignored) sessions, runs, harvest, experiments
        └── traces/                     # (gitignored) JSONL trace spans
```

### `org.yaml` Schema (Example: `orgs/game-dev-studio/org.yaml`)

```yaml
schema_version: 1
id: game-dev-studio
name: Game Dev Studio
description: Custom game development organization targeting our Unity/Unreal game repo.
owner: benjamin
created_at: "2026-12-26T00:00:00Z"
status: active

# Optional separate target project repository on disk (defaults to code root if omitted)
target_repo:
  path: "D:/projects/my-game"
  default_branch: main

default_workflow: game-feature-delivery
active_roles:
  - role-planner
  - role-researcher
  - role-coordinator
  - role-game-engine-implementer
  - role-game-uiux-implementer
  - role-3d-artist-implementer
  - role-tester
  - role-reviewer
  - role-security-reviewer

template:
  id: base-software-dev
  version: "1.0.0"
  git_sha: "b6c4bbc6"
  selected_ids:
    - role-planner
    - role-researcher
    - role-coordinator
    - role-tester
    - role-reviewer
    - role-security-reviewer
  file_hashes: {}

# Deleted starter IDs that template-sync proposals must never resurrect
excluded_ids:
  - role-implementer

# Mandatory base guardrails + optional pinned shared policies
shared_policies:
  - id: policy-secrets
    version: "1.0.0"
    mode: mandatory
  - id: policy-destructive-ops
    version: "1.0.0"
    mode: mandatory

evals:
  injection_suite: evals/injection_suite
  role_evals: evals/roles
  cases: evals/cases
  gate_thresholds:
    tier1_min: 1.0
    tier2_min: 0.75
  holdout_budget: 20

completion:
  changelist: true
```

---

## 4. Single-Org Coupling Inventory (Codebase Audit @ `b6c4bbc6`)

### 4.1 Python Path & Root Discovery
- **Hardcoded marker `knowledge/policy-auth.md`** (deleting that policy breaks root discovery):
  - `packages/pipeline/src/pipeline/session_hook.py:42-51`
  - `packages/pipeline/src/pipeline/export_ui.py:43-48`
  - `packages/pipeline/src/pipeline/role_injection_export.py:21-30`
  - `packages/pipeline/src/pipeline/closedloop_harvest.py:40-45`
  - `packages/pipeline/src/pipeline/flow.py:24-30`
  - `packages/pipeline/src/pipeline/page_notes.py:63-69`
  - `packages/pipeline/src/pipeline/run_cases.py:40-48, 78-83`
  - `packages/knowledge/src/knowledge/mcp_server.py:24-30`
  - `packages/runtime/src/realityrode_runtime/knowledge_tools.py:8-12`
  - `packages/runtime/src/realityrode_runtime/mcp_client.py:15-18`
- **Sessions, runs & cross-worktree aggregation:**
  - `session_hook.py:214-219, 297-303, 926-927` writes `--worktree` sessions to `data/experiments/sessions`.
  - `dashboard_export.py:48-127, 165-198` and `export_ui.py:80-90` aggregate all worktrees unless `--data-dir` is passed and dedupe by bare `run_id`.
- **Trace fallbacks & defaults:**
  - `export_ui.py:181-194` falls back to cwd/code-root trace files; defaults in `realityrode_runtime/tracing.py:17, 87`, `telemetry.py:20`, `run_cases.py:49, 73`.
- **Evals, closed loop, experiments & authoring:**
  - `injection_benchmark.py:56-61`, `export_ui.py:131`, `ci_gate.py:47-57` (hardcodes `auth-happy`/`auth-timeout`), `harness/ci_gate.py:22`, `metrics/ci_gate.py:19-27`.
  - `closedloop_harvest.py:57-78, 300-328`, `closedloop.py:84`, `experiment_registry.py:107-121`, `experiment_runner.py:182, 202`, `experiment_loop.py:3, 114`.
  - `new_doc.py:146-147, 325` exports to `knowledge_dir.parent/dashboard/public/data`; `mcp_server.py:108-140` and `page_notes.py:72-100` assume `knowledge.parent` is the code repo; `drafter.py:455-460` falls back to cwd.
  - `git_enforcement.py:14-19, 173-181`, `.gitignore:30, 41-43`, `pr_changelist_hook.py:481`.

### 4.2 Hardcoded Roles & Workflows
- `injection_benchmark.py:23-31, 413-415, 530-531, 730`: `CANONICAL_ROLES` silently omits custom roles from the confusion matrix.
- `session_hook.py:25-36, 54-77, 659-661, 1293`, `dashboard_export.py:18-25, 130-162, 350`, `closedloop_harvest.py:156`: missing workflows silently restore 6 default steps, hardcode rework target `role-implementer`, and fall back to `role-planner`.
- `role_injection_export.py:414-475` and `export_ui.py:391, 400-409`: assume `feature-delivery`, `role-coordinator`, `policy-pr-changelist`, and `role-planner`.
- `dashboard/src/pages/Studio.tsx:51, 71-73, 726`, `drafter.py:187, 211`, `dashboard/src/pages/Workflow.tsx:47, 114`: fixed UI/drafter defaults.

### 4.3 Dashboard & Vite Dev Server
- `dashboard/vite.config.ts:10`, `dashboard/server/liveDataPlugin.ts:9, 11-14, 93-114, 147-161, 214-218`, `authoringPlugin.ts:13-15, 188-190, 265-266`, `notesPlugin.ts:10-12, 113, 172-185`: single repo root, single debounce timer, flat `/data/*.json` filenames.
- `dashboard/src/lib/api.ts:251-272, 404, 495-630`, `App.tsx:19-34`, `shell.tsx:19-30, 124`, `Knowledge.tsx:62, 73`: unscoped routes and fetch URLs.

---

## 5. Runtime, CLI, MCP & External Agent Switching

### Three-Root Resolver (`pipeline.org_resolver`)
Introduce a pure-stdlib resolver shared by `pipeline`, `knowledge`, and `runtime` that cleanly separates three paths:
1. **`code_root`** — The RealityRode repository containing `packages/`, `templates/`, `shared/`, and `dashboard/`.
2. **`org_root`** — `code_root` for `default`, or `code_root/orgs/<org-id>/` for named orgs (resolved strictly with path confinement and slug validation `^[a-z0-9][a-z0-9-]*$`, rejecting Windows reserved device names and case collisions).
3. **`target_repo_root`** — From `org.yaml`'s `target_repo.path` (defaulting to `code_root` if omitted), used by `git_enforcement.py`, worktree checks, and `pr_changelist_hook.py`.

### Resolution Precedence & Session Binding
- **New sessions / CLI commands:** `--org <org-id>` > `RR_ORG` env var > local active-org pointer (`~/.reality-rode/active-org` or `.rr-active-org`) > `default`.
- **Fail closed:** Unknown `--org` IDs raise an error instead of falling back to `default`. Path overrides escaping the active org root are rejected.
- **Session immutability:** Every session stamps `org_id` at `admit` time; subsequent `record` / `handoff` / `rework` calls reject conflicting `--org` flags.
- **MCP & external harnesses:** Each MCP server process binds to one org at startup (`--org` / `RR_ORG`). OpenCode and Grok Bot pass `--org` or `RR_ORG` explicitly and carry `org_id` in every handoff payload. Switching orgs in the Dashboard never mutates the CLI active-org pointer.

---

## 6. Per-Org Benchmarks, Research, Traces & Closed-Loop Isolation

- **Data stamping & deduplication:** Stamp `org_id` on sessions, runs, trace spans, harvest candidates, proposals, experiments, and reports; reject cross-org mismatches and dedupe by `(org_id, run_id)`.
- **No cross-root trace leakage:** Disable cwd/code-root trace fallbacks for non-`default` orgs; aggregate worktrees only within the same `org_id`. New orgs start with clean `data/`, `traces/`, and `research/` directories.
- **Dynamic benchmarks & deleting `role-implementer`:**
  - Today, 24 of 67 cases in `evals/injection_suite/cases/*.yaml` reference `role-implementer`, and custom roles are silently dropped from the confusion matrix.
  - **Fix:**
    1. Keep the original 67-case suite at repo root as a **frozen shared engine-regression suite** run by `pipeline.ci_gate` to verify the injector engine itself.
    2. Derive per-org confusion matrices dynamically from the org's active roles (never hardcoded `CANONICAL_ROLES`).
    3. When a user deletes a role (e.g., `role-implementer`) and creates replacements (`role-game-engine-implementer`, etc.), stage an atomic delete/rewrite proposal that updates org workflows, retires or remaps affected org eval cases while preserving dev/holdout splits, and generates starter evals for each new role.
    4. **Close the empty-suite CI loophole:** Fail `ci_gate` if an org has 0 Tier 1 dev cases (`injection_benchmark.py:692-699` currently passes on an empty failure list).
- **Per-org closed loop & experiments:** Keep harvest quarantine, dev-only promotion, holdout evaluation budgets, and experiment `write_paths` confined strictly inside `orgs/<org-id>/`.

---

## 7. Dashboard UX & Studio Integration

- **Shell Org Switcher & Scoped Routing:**
  - Add an org switcher dropdown in `dashboard/src/components/shell.tsx` showing active org name, target repo indicator, and quick link to `+ New Organization`.
  - Scope all app routes under `/o/:orgId/...` (redirecting legacy unscoped routes to `/o/default/...`), prefix internal links (`Agents.tsx`, `Traces.tsx`, `Knowledge.tsx`, `Workflow.tsx`, `Studio.tsx`), and key page roots on `orgId` so switching orgs cleanly resets local component state.
- **"New Organization from Template" Wizard:**
  1. Name, slug (validated for cross-platform/Windows safety), description, and optional target project repo path.
  2. Select base template (starting with `base-software-dev`).
  3. Toggle which starter roles, policies, and workflows to include (mandatory base policies are pre-checked and badged as mandatory; removing requires explicit confirmation).
  4. Auto-resolve dependencies (workflows referencing unchecked roles show a clear warning/fixup preview).
  5. Preview manifest (`org.yaml`) + starter files -> create org (definitions + starter evals only; empty `data/` and `traces/`).
- **Studio Role/Policy Deletion:**
  - Add a reviewed delete proposal flow in `/studio` + `pipeline.authoring` that previews every workflow step, `required_ids` reference, and eval case impacted before promoting the deletion and recording the ID in `org.yaml`'s `excluded_ids`.
- **Multi-Org Server Endpoints (`liveDataPlugin.ts`, `authoringPlugin.ts`, `notesPlugin.ts`):**
  - `GET /api/orgs` and authenticated `POST /api/orgs` (same loopback + Host/Origin + Bearer token protections as `/api/author/*`).
  - Serve `/data/orgs/<org-id>/<file>.json` and static `orgs.json`, with per-org export temp dirs, per-org debounce timers, watchers on `orgs/`, and **404** (never silent fallback to `default`) when an org or file is missing.

---

## 8. Phased Implementation Plan

### Phase 1 — Foundation & Resolver
- Add `pipeline.org_resolver` (stdlib) separating `code_root`, `org_root`, and `target_repo_root` with strict slug/path confinement.
- Define `org.yaml` schema and validator (`packages/knowledge` + `packages/pipeline`).
- Implement `default` org compatibility mode at repo root and remove hardcoded `knowledge/policy-auth.md` root discovery.
- Remove silent fallback to 6-step `feature-delivery` / `role-implementer` / `role-planner` when an org defines its own workflows/roles.
- Create `templates/base-software-dev/` and `shared/policies/` with CLI `python -m pipeline.orgs list|create|show|validate`.
- **Acceptance:** Existing 349+ pytest suite and `pipeline.ci_gate` pass untouched for `default`; creating a sample `game-dev-studio` org via CLI succeeds with valid `org.yaml` and isolated paths.

### Phase 2 — Per-Org Isolation (Runtime, Traces, Evals & MCP)
- Add `--org` / `RR_ORG` / active-org pointer across `session_hook`, `export_ui`, `authoring`, `drafter`, `new_doc`, `closedloop_harvest`, `experiment_runner`, and `knowledge.mcp_server`.
- Stamp `org_id` on sessions, runs, spans, harvest candidates, and proposals; dedupe by `(org_id, run_id)`; disable cross-root trace fallbacks for non-`default` orgs.
- Make `injection_benchmark.py` confusion matrices dynamic from org active roles; separate frozen 67-case engine suite from per-org suites; fail CI on 0 Tier 1 dev cases.
- Route `git_enforcement.py` and `pr_changelist_hook.py` against `target_repo_root` when configured in `org.yaml`; update `.gitignore` for `orgs/*/data/` and `orgs/*/traces/`.
- **Acceptance:** End-to-end test running a session, trace export, benchmark, and proposal promotion in `game-dev-studio` (with `role-implementer` deleted and 3 custom game roles added) with zero bleed into `default`.

### Phase 3 — Dashboard & Studio Multi-Org UX
- Update `liveDataPlugin.ts`, `authoringPlugin.ts`, and `notesPlugin.ts` for per-org endpoints, watchers, debounce timers, and 404 isolation.
- Add `GET /api/orgs` and authenticated `POST /api/orgs` behind existing loopback + Bearer security checks.
- Add shell org switcher, `/o/:orgId/...` routing, org-scoped `api.ts`, and the "New Organization from Template" wizard.
- Add reviewed role/policy deletion proposals in `/studio` with workflow/eval rewrite preview and `excluded_ids` tracking.
- **Acceptance:** `npx tsc --noEmit`, `npm run build`, `npm run smoke`, and live Vite probes confirm switching between `default` and a newly created org isolates all 8 dashboard pages and `/studio` authoring.

### Phase 4 — Shared Policies, Reviewed Template Sync & Org Packaging
- Enforce mandatory base policies (`mode: mandatory`) with explicit confirmation to override (ready to host future token-budget and prompt-injection base guardrails).
- Implement three-way template-sync proposal generation (`python -m pipeline.orgs sync-template --org <id>`) honoring `excluded_ids` and `file_hashes`.
- Add `export-pack` / `import-pack` commands producing self-contained, versioned org archives with benchmark provenance—laying the foundation for verified, subscription-based industry organization packs.
- **Acceptance:** Updating a template policy generates a clean reviewable proposal in customized orgs without resurrecting deleted roles; mandatory base policy overrides are blocked unless explicitly confirmed.

---

## 9. Key Risks & Mitigations

| Risk | Mitigation |
| --- | --- |
| Deleting a role referenced by an active session | Check active sessions in `orgs/<org-id>/data/` before promoting a delete proposal; block or require session closure first. |
| Windows reserved names / case collisions (`CON`, `PRN`, `GameDev` vs `gamedev`) | Enforce lowercase kebab-case `^[a-z0-9][a-z0-9-]*$` and reject Windows reserved device names in `org_resolver`. |
| Cross-org metric/trace contamination | Stamp `org_id` on every artifact, dedupe by `(org_id, run_id)`, return 404 on missing org files, and key React routes on `orgId`. |
| Holdout leakage or empty-eval CI bypass | Keep holdout budgets per org and fail `ci_gate` if an org has 0 Tier 1 dev cases. |
| Test regressions from hardcoded `role-implementer` / `feature-delivery` in 29 existing files | Keep `default` org at repo root during Phases 1–3 and isolate engine-regression tests from org-specific fixtures. |
