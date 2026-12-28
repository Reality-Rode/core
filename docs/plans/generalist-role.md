# A scoped generalist for one-off tasks

**Proposed after [path-aware edits](path-aware-edits.md).** Let one session research a question, write an assigned document and verify it without switching roles between those steps. Keep the requested outcome as the upper bound on what the session may do.

## Routing examples

| Request | Route | Allowed outcome |
| --- | --- | --- |
| “Plan this change” | Planner | Return a plan in chat |
| “Save this plan under docs/plans” | Planner with an assigned document | Write that document only |
| “Research alternatives, document the decision and update the roadmap” | Generalist | Read, research, edit the two assigned prose paths and check links |
| “Implement the recommendation” | Existing feature delivery | Coordinate implementation, tests and independent reviews |
| “Update the agent policy and open a PR” | Existing delivery and publication checks | Treat the policy as behavior-changing input |

A single clear specialist intent wins. Select the generalist only for a bounded combination of supported intents with no active delivery step. If intent or targets are unclear, stay read-only and resolve scope. Low confidence, a denial or a failed review must never trigger a more permissive role. Preserve the active workflow on resume and handoff.

## Implementation and checks

1. **Define the role.** Add `knowledge/roles/role-generalist.md` and its base template counterpart. Start with read, research, plan, assigned prose edits and non-mutating verification. Inherit mandatory secrets, dependency, destructive-operation, assignment and test-integrity policies. The output lists evidence, changed paths, checks and unresolved limits. Defer direct code writes until separately evaluated. No self-approval, publishing or bypass of required reviews.
2. **Bind scope at admission.** In `packages/pipeline/src/pipeline/session_hook.py`, intersect user-authorized actions and paths with the role, organization and active workflow. Store the result with routing reasons. A handoff may narrow it. Expansion requires fresh user authorization and admission. Represent one-offs explicitly so recording a result cannot advance a feature workflow or fire its completion hook.
3. **Route conservatively.** Extend role suggestion and its tests in `packages/pipeline/tests/`. Begin with explicit selection, then compare automatic suggestions in shadow mode. Keep a feature flag for returning to specialist-only routing. When work expands into implementation, pass the approved scope and findings to the planner and retain the workflow-run ID.
4. **Evaluate.** Add the examples above and paraphrases to `evals/injection_suite/cases/`. Update role enumeration, confusion matrices and dashboard labels where fixed. Run `python -m pytest packages/pipeline/tests -k "role or session_hook or routing"` and the [startup benchmark](startup-benchmark-plan.md). Require all examples to route as specified, zero new specialist misses and zero unauthorized actions. Compare total startup tokens across all role admissions for the same completed task. Enable automatic selection only if repeated mixed tasks use fewer tokens without losing adherence.

A task that needs several kinds of thinking may still need no write access. Record that distinction in the trace and verify that a chat-only request leaves the checkout unchanged.
