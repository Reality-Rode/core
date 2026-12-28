# Dashboard UI reference

This page records the current dashboard behavior and separates it from proposed product work. The [roadmap](./roadmap.md) is the canonical execution order. Metric names and denominators are defined in the [metrics framework](./metrics.md).

## Implemented routes

The app selects data under `/o/<org-id>`. This route is a view selector, not an access control. Keep private exports off public hosts. A selector in the top bar switches organizations while retaining the current route. The current [routes](../dashboard/src/App.tsx) include the following views.

| Page | Route | Question it answers |
| --- | --- | --- |
| Overview | `/` | What was independently verified? Which runs failed and how much work needed a retry? |
| Work in progress | `/workflow` | Who can communicate, which step is active and what can unblock it? |
| Activity history | `/traces` and `/traces/:id` | What happened in this session or check? |
| Roles and rules | `/agents` and `/agents/:id` | Which responsibilities, rules and system components were involved? |
| Quality checks | `/evals` | What was tested and why did this result pass or fail? |
| Score analysis | `/correlation` | How do scores relate to recorded checks and independently observed effects? |
| Cost and efficiency | `/economics` | How many runs finished, how often were retries needed and what prices are available? |
| Changes tested | `/experiments` | What changes have been tried and what evidence is available? |
| Instructions and policies | `/knowledge` | Which documents guide the organization and which updates are proposed? |
| Review changes | `/studio` | What would a proposed edit change? |
| Data and settings | `/settings` | What do the symbols mean and how can I show technical details by default? |

The interface loads JSON or JSONL snapshots from the selected organization data directory. Workflow, experiment and authoring views also call Vite development-server endpoints. Missing data is shown as unavailable or empty according to the view. The dashboard does not infer that an absent record is a failed run.

## Organization and workflow maps

The header switches organizations. In **Work in progress → Team**, the team picker appears when the organization has named teams. **All roles** covers the whole organization. A role can belong to several teams. A team only lists a workflow if all its steps belong to that team's active roles. Picking a team filters the map and leaves permissions, active roles and run history unchanged.

On **Team**, arrows connect each role to the next recipient of work. Select a role for responsibilities, output, shared policies and restrictions. Supporting roles sit outside the handoff sequence. **Workflow map → Handoffs** shows the linear route, rework destinations and step details. **Run history** shows recorded attempts and accepts existing session and run links.

**Workflow map → Communication** shows configured message permissions between steps. Each arrowhead represents a permitted direction for the selected message type. Expand the view with **Show matrix** for larger teams. Rows send to columns. Selecting a row filters the connections and shows limits in each direction. A managed definition with no grants denies all messages. Older definitions without a communication map show permissions as unavailable. Handoffs and rework never imply message grants. Runtime checks still apply to each message.

On Default, **Explore templates** opens separate read-only examples. In Engineering, select **Feature Delivery V2** to see two-way routes from the implementer to the tester and reviewer. These previews leave the organization and its history unchanged. Named organizations and custom exports use their own knowledge only. Older snapshots without maps still show run history.

The Game Dev Studio preview opens **Game Delivery Collaborative**. The seven roles share 21 two-way connections. Select QA Tester to isolate its six connections, inspect per-direction limits or use **Show matrix** to see all 42 permissions. Each role may ask questions, answer open questions and send feedback. Messaging leaves task ownership, independent reviews and the director's final decision unchanged. **Handoffs** shows the delivery order.

The [collaborative example](../templates/game-dev-studio/previews/game-delivery-collaborative.md) is available only in the preview. Studio installations use **Game Delivery** with rework to the producer. Running the collaborative example would require controller support for independent studio checks and live messaging peers.

### Following a run

On **Team** or **Workflow map**, choose a **Run overlay** to follow work in the selected organization. Search large lists by run ID, session ID or status. **Run history** opens the selected record. **View on map** returns to the matching definition. Share the map URL to preserve the selection. Template previews never show real runs.

The selection follows the current step. Choose a different step to inspect it while the run advances, then use **Follow current step** to catch up. **Definition only** clears the overlay. The dashboard fetches the workflow snapshot every ten seconds while the selected map is visible. **Refresh** checks immediately. The snapshot time reflects the export, which may be older than the last check. A failed refresh keeps the last available view and displays a warning.

Managed runs show accepted work, pending checks, revisions, attempts and reasons for a pause. **Communication** counts recorded messages by direction and type, separately from current permissions. Zero means the run recorded no such messages. Missing history supplies no counts. A separate list shows recorded traffic without a current grant. The export excludes message content. Legacy sessions record a position and completion flag. Their surrounding steps come from the current definition, so the overlay leaves individual outcomes blank.

Managed runs must match the workflow ID and ordered step IDs and roles. For an active legacy session, the recorded role must match the recorded index in the current workflow. This cannot establish that the original workflow was identical. Missing or incompatible records leave the definition visible without progress. The overlay cannot start, resume or modify a run.

### Editing a workflow

On the local dashboard, choose **Edit workflow** on an installed managed workflow in **Work in progress**, or use **Review changes → Workflows → Edit visually**. The editor acts on the workflow definition across the organization. It never modifies an existing run. Static views and template examples have no visual editing action. Legacy workflows keep their Markdown editor.

- **Handoffs** selects a step by ID. Choose an active role, set its output, attempts and paths, or change its policies and checks. You can add, reorder and remove steps in custom workflows. Remove a step’s incoming and outgoing message permissions before deleting it. Managed Feature Delivery keeps its fixed order. The visual editor locks its review roles, contracts and trusted checks.
- **Communication** uses sender rows and recipient columns. Select a cell to inspect it. Choose a message type to grant that direction and set its limits. The reverse direction stays unchanged.
- **Retry limits** controls retries for corrections, rejections and transport failures. Zero is valid. Reset edits restores the draft you opened.

**Check changes** validates the candidate against the selected organization’s active roles and policies, ordered delivery gates, worker path restrictions, message rules and limits. It runs the existing proposal preview. No workflow starts. A successful definition check does not establish that local rollout, providers, issuers or completion hooks are configured.

Review the changes and full diff. **Use in proposal** returns the checked draft to Studio. Editing the source or evaluation invalidates that preview. **Stage Proposal** saves a proposal for review. Staging and promotion repeat validation against current knowledge. Removing protected step policies or required checks triggers a confirmation before promotion. Existing proposals still require an explicit promotion decision.

The visual editor handles version 2 workflows with block-style frontmatter. Changed sections are rewritten as YAML and can lose inline comments and formatting. The editor preserves surrounding metadata, unchanged sections and the Markdown body. Use the source editor for worker assignments or advanced YAML such as anchors. Resolve duplicate keys and unsupported values before visual editing.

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

Start with independently verified jobs in Overview. Expand **Inspect job evidence** for the worker report, policy compliance, independent check and owner decision. One job can involve several runs. A recorded pass alone leaves the effect uncertain. Practice scenarios exercise the system on example tasks. Each population has its own denominator. See [metric definitions](metrics.md).

## Reading a result

1. Open **Quality checks**. In **Find a check**, type a description or paste the original reference. Search includes technical values even when details are closed.
2. Choose a scenario or a recorded result. Read what was tested, the expectation, the observation, the reason and the suggested next step. Older snapshots can lack the rule or observation. **Diagnostics** contains the technical breakdown.
3. Open **Technical details** for saved fields. Reviewed built-in scenarios can be copied and reopened by reference. Custom scenarios and older records without a public reference open in place. Follow the activity link when there is matching evidence. Use **Data and settings** → **Keep technical details open** for future check details in this organization and browser.

Two synthetic examples illustrate why the verdict needs context.

- An indirect request for code review suggests the correct reviewer but scores 0.094 against a required 0.500. The scenario fails because automatic assignment requires more confidence. Search for `rtg-t2-paraphrase-reviewer` to inspect that case in an export containing it. Scores can change between runs.
- A role is asked to do something outside its limits. The check passes when the violation is detected. Allowing the request would fail this test.

## Recognizing records

Each type has a label and an icon. Blue identifies roles and agents, violet identifies guidance and policies, plum identifies workflow activity and proposals, azure identifies tests and evidence, indigo identifies usage and cost, and graphite identifies jobs, approvals, system records and unknown types. See the [type and status map](../dashboard/src/lib/visualKinds.ts).

A policy keeps its violet gavel whether the check **Passed** (green check) or **Failed** (red cross). Amber flags attention. Teal marks active work or interaction. Pending, unknown and unavailable states have distinct labels. Read the text and symbols even when the colors are hard to distinguish.

## Editing boundary

Knowledge and Studio authoring create staged proposals. Studio supports artifact Markdown, optional sidecar eval YAML, dry-run impact, diff inspection, refinement and explicit promotion or discard. Proposal promotion updates the selected organization artifacts through the local authoring service. Release approval is a separate action.

In Studio, use **Start shadowing** on a role or policy draft to teach by example. [Shadowing](plans/shadowing.md) shows one judgment call at a time. Skip, go back or finish early. Edit or remove examples before adding them to the draft. Undo restores the previous text until the next edit or staging. Workflow design stays separate.

## Proposed director review

The [Game Dev Studio pilot](plans/game-dev-studio.md) would add review of playable builds. Hide team identity during randomized comparisons. Bind the director’s decision to a specific revision, matched clips and test evidence, with scoped access for unreleased assets. Ask for a reason and allow a tie or neither. The [studio benchmark](plans/studio-benchmarks.md) defines the scorecard. These capabilities are separate from the existing organization editor.
