# Dashboard UI reference

This page records the current dashboard behavior and separates it from proposed product work. The [roadmap](./roadmap.md) is the canonical execution order. Metric names and denominators are defined in the [metrics framework](./metrics.md).

## Implemented routes

The app selects data under `/o/<org-id>`. This route is a view selector, not an access control. Keep private exports off public hosts. A selector in the top bar switches organizations while retaining the current route. The current [routes](../dashboard/src/App.tsx) include the following views.

| Page | Route | Question it answers |
| --- | --- | --- |
| Overview | `/` | What was independently verified? Which runs failed and how much work needed a retry? |
| Work in progress | `/workflow` | What step is active and what can unblock it? |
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
