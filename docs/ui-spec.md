# Dashboard UI reference

This page records the current dashboard behavior and separates it from proposed product work. The [roadmap](./roadmap.md) is the canonical execution order. Metric names and denominators are defined in the [metrics framework](./metrics.md).

## Implemented routes

The app selects data under `/o/<org-id>`. This route is a view selector, not an access control. Keep private exports off public hosts. A selector in the top bar switches organizations while retaining the current route. The current [routes](../dashboard/src/App.tsx) include the following views.

| Route | Current purpose |
| --- | --- |
| `/` | Overview cards and trends from exported metric snapshots, with availability and sample counts where supplied. |
| `/agents` and `/agents/:id` | Role, policy and system inventory with available run and evaluation details. |
| `/traces` and `/traces/:id` | Session and evaluation records, spans, outcomes and trace details. |
| `/knowledge` | Organization knowledge inventory and supported edit proposals. |
| `/workflow` | Organization chart, workflow map and recorded runs for the selected organization. |
| `/studio` | Authoring and review of role, policy and workflow proposals, including dry-run impact where available. |
| `/experiments` | Campaign and hypothesis data when the exported experiment snapshot is available. |
| `/economics` | Token and cost records available in the economics data. |
| `/evals` | Evaluation cases, results and search. |
| `/correlation` | Evaluation scores versus recorded passes, with a correlation summary. |
| `/settings` | Current organization settings and operational controls. |

The interface loads JSON or JSONL snapshots from the selected organization data directory. Workflow, experiment and authoring views also call Vite development-server endpoints. Missing data is shown as unavailable or empty according to the view. The dashboard does not infer that an absent record is a failed run.

## Organization and workflow maps

Open **Workflow → Organization** and select a role to inspect its responsibilities, output, shared policies and restrictions. Lines connect roles to the selected workflow. They do not imply that one person reports to another. Supporting roles sit outside that workflow's ordered steps.

Use **Workflow map** to follow handoffs. Select a step for its required checks, output and attempt limit. Expand the guidance for human decisions. The map describes definitions. **Run history** shows recorded attempts and accepts existing session and run links.

The default dashboard includes two read-only examples from the starter templates. In Engineering, compare the legacy return to the implementer with managed rejection of a specific submission. In Game Dev Studio, select QA Tester to see the reviewer handoff and the return to the producer. The director's playtest decision is described in guidance. Selecting an example does not create an organization, switch the active organization, start a workflow or change the history shown.

Named organizations and custom exports use their own knowledge only. Refresh the export to pick up changed definitions. Older snapshots without maps continue to show run history.

## Metric display and interpretation

Overview separates recorded pass rate from task outcome verification. Expand per-job evidence to inspect policy, worker declaration, effect and owner approval by intake position. Empty intake and missing independent labels stay visible. Knowledge consultation measures document coverage. The correlation view compares scores with recorded passes. Overview reports the independent correlation separately. Filter Evals by `outcome-integrity` to check the offline controls. See [metric definitions](metrics.md) for denominators and limitations.

## Editing boundary

Knowledge and Studio authoring create staged proposals. Studio supports artifact Markdown, optional sidecar eval YAML, dry-run impact, diff inspection, refinement and explicit promotion or discard. Proposal promotion updates the selected organization artifacts through the local authoring service. Release approval is a separate action.

In Studio, use **Start shadowing** on a role or policy draft to teach by example. [Shadowing](plans/shadowing.md) shows one judgment call at a time. Skip, go back or finish early. Edit or remove examples before adding them to the draft. Undo restores the previous text until the next edit or staging. Workflow design stays separate.

## Proposed director review

The [Game Dev Studio pilot](plans/game-dev-studio.md) would add review of playable builds. Hide team identity during randomized comparisons. Bind the director’s decision to a specific revision, matched clips and test evidence, with scoped access for unreleased assets. Ask for a reason and allow a tie or neither. The [studio benchmark](plans/studio-benchmarks.md) defines the scorecard. These capabilities are separate from the existing organization editor.
