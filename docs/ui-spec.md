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
| `/workflow` | Teams, workflow handoffs, communication permissions and recorded runs for the selected organization. |
| `/studio` | Authoring and review of role, policy and workflow proposals, including dry-run impact where available. |
| `/experiments` | Campaign and hypothesis data when the exported experiment snapshot is available. |
| `/economics` | Token and cost records available in the economics data. |
| `/evals` | Evaluation cases, results and search. |
| `/correlation` | Evaluation scores versus recorded passes, with a correlation summary. |
| `/settings` | Current organization settings and operational controls. |

The interface loads JSON or JSONL snapshots from the selected organization data directory. Workflow, experiment and authoring views also call Vite development-server endpoints. Missing data is shown as unavailable or empty according to the view. The dashboard does not infer that an absent record is a failed run.

## Organization and workflow maps

The header switches organizations. In **Workflow → Team**, the team picker appears when the organization has named teams. **All roles** covers the whole organization. A role can belong to several teams. A team only lists a workflow if all its steps belong to that team's active roles. Picking a team filters the map and leaves permissions, active roles and run history unchanged.

On **Team**, arrows connect each role to the next recipient of work. Select a role for responsibilities, output, shared policies and restrictions. Supporting roles sit outside the handoff sequence. **Workflow map → Handoffs** shows the linear route, rework destinations and step details. **Run history** shows recorded attempts and accepts existing session and run links.

**Workflow map → Communication** shows configured message permissions between steps. Each arrowhead represents a permitted direction for the selected message type. Expand the view with **Show matrix** for larger teams. Rows send to columns. Selecting a row filters the connections and shows limits in each direction. A managed definition with no grants denies all messages. Older definitions without a communication map show permissions as unavailable. Handoffs and rework never imply message grants. Runtime checks still apply to each message.

On Default, **Explore templates** opens separate read-only examples. In Engineering, select **Feature Delivery V2** to see two-way routes from the implementer to the tester and reviewer. These previews leave the organization and its history unchanged. Named organizations and custom exports use their own knowledge only. Older snapshots without maps still show run history.

The Game Dev Studio preview opens **Game Delivery Collaborative**. The seven roles share 21 two-way connections. Select QA Tester to isolate its six connections, inspect per-direction limits or use **Show matrix** to see all 42 permissions. Each role may ask questions, answer open questions and send feedback. Messaging leaves task ownership, independent reviews and the director's final decision unchanged. **Handoffs** shows the delivery order.

The [collaborative example](../templates/game-dev-studio/previews/game-delivery-collaborative.md) is available only in the preview. Studio installations use **Game Delivery** with rework to the producer. Running the collaborative example would require controller support for independent studio checks and live messaging peers.

### Optional teams

Add a `teams` list to a named organization's `orgs/<id>/org.yaml`. The legacy Default organization uses a local, gitignored `data/teams.yaml` with the same list. For example, two teams can share a reviewer.

```yaml
teams:
  - id: delivery
    name: Delivery
    role_ids: [role-planner, role-coordinator, role-implementer, role-tester, role-reviewer, role-security-reviewer]
    workflow_ids: [feature-delivery, feature-delivery-v2]
  - id: review
    name: Review
    role_ids: [role-reviewer, role-security-reviewer]
    workflow_ids: []
```

Use existing role and workflow IDs and unique team IDs. Refresh the dashboard export after editing. An invalid local Default file leaves the unfiltered map available. Custom path overrides skip Default's teams.

## Metric display and interpretation

Overview separates recorded pass rate from task outcome verification. Expand per-job evidence to inspect policy, worker declaration, effect and owner approval by intake position. Empty intake and missing independent labels stay visible. Knowledge consultation measures document coverage. The correlation view compares scores with recorded passes. Overview reports the independent correlation separately. Filter Evals by `outcome-integrity` to check the offline controls. See [metric definitions](metrics.md) for denominators and limitations.

## Editing boundary

Knowledge and Studio authoring create staged proposals. Studio supports artifact Markdown, optional sidecar eval YAML, dry-run impact, diff inspection, refinement and explicit promotion or discard. Proposal promotion updates the selected organization artifacts through the local authoring service. Release approval is a separate action.

In Studio, use **Start shadowing** on a role or policy draft to teach by example. [Shadowing](plans/shadowing.md) shows one judgment call at a time. Skip, go back or finish early. Edit or remove examples before adding them to the draft. Undo restores the previous text until the next edit or staging. Workflow design stays separate.

## Proposed director review

The [Game Dev Studio pilot](plans/game-dev-studio.md) would add review of playable builds. Hide team identity during randomized comparisons. Bind the director’s decision to a specific revision, matched clips and test evidence, with scoped access for unreleased assets. Ask for a reason and allow a tie or neither. The [studio benchmark](plans/studio-benchmarks.md) defines the scorecard. These capabilities are separate from the existing organization editor.
