# Separate documentation edits from changes to agent behavior

**Partially implemented.** The [Game Dev Studio operator guide](game-dev-studio.md#optional-documentation-edits-for-a-directory-team) covers the team-specific opt-in for ordinary documents under `docs/`. The general-purpose permission model below remains proposed, including enforcement before tool execution.

This broader plan describes the desired default for other teams. A planner asked to save a plan should be able to write the assigned plan without acquiring permission to rewrite its own instructions. A Markdown file's location and its consumers determine the permission it needs.

## Reproduce the boundary

Today [tool mapping](../../packages/pipeline/src/pipeline/session_hook.py#L336) emits `edit-code` for writes. [Git enforcement](../../packages/pipeline/src/pipeline/git_enforcement.py#L280) also treats every non-runtime change as code when code edits are forbidden. A planner saving a benchmark plan therefore failed alignment. Merely splitting file extensions would also let that planner change the policies that govern its next run.

## Decision table, first match wins

| Target | Decision | Example |
| --- | --- | --- |
| Outside the assigned repository, unresolved path, unsafe link or uninspectable target | Block and report the reason | A symlink from a plans folder into knowledge |
| Agent instruction filenames at any depth, loaded knowledge, role, policy, workflow, template, skill, prompt, evaluation or automation inputs | Require `edit-code` plus existing ownership and review rules | `docs/plans/AGENTS.md`, `knowledge/roles/role-planner.md`, organization copies, `SKILL.md`, CI files |
| Files used by delivery tooling | Keep existing controlled write permissions | Root `CHANGELIST.md` feeds the PR hook |
| Ordinary Markdown under `docs/plans/` or exactly `docs/roadmap.md`, with no registered machine consumer | `edit-docs` when explicitly assigned | `docs/plans/startup-benchmark-plan.md` |
| All other tracked or new non-runtime paths | Require `edit-code` pending explicit classification | Root README, source, scripts, configuration, unknown Markdown |

Keep existing runtime exclusions isolated from authorization. A telemetry exclusion cannot grant write access. Inventory loaders and machine-consumed paths before enabling any prose location. Protect newly registered consumers in the same change that introduces them. Organizations can narrow the prose list. They cannot override protected entries. Use the policy snapshot from admission so a patch cannot authorize itself.

## Delivery sequence

1. **Classify once.** Add `packages/pipeline/src/pipeline/edit_scope.py` and `packages/pipeline/tests/test_edit_scope.py`. Normalize paths against the assigned repo root with platform-aware case and separator handling. Check lexical and resolved paths, including the nearest existing parent for creates. Reject traversal, ambiguous aliases and links through symlinks or junctions. Match entire path components. Return the action and matched rule. Table tests must cover every row, both slash styles, nested instructions, lookalike directories and org overrides.
2. **Enforce at both boundaries.** Update `session_hook.py`, `git_enforcement.py` and `alignment.py` in that package. Classify every patch target before writes where the adapter allows it. Recheck actual staged, unstaged, deleted, committed and new paths against the session baseline at record time, including shell writes. Check both endpoints of moves and copies. Reject the whole proposed patch if any target fails. Where only retrospective checks exist, fail alignment and block handoff. Do not claim prevention. Ignore unchanged pre-existing dirt. Always apply assignment checks independently of action checks.
3. **Migrate roles explicitly.** Update `knowledge/roles/` and corresponding base template cards. Require explicit docs permission and a bounded assignment. Preserve legacy read-only behavior for every unmigrated role that forbids code edits. Permit planners to save requested prose only. Reviewers remain read-only. Keep publication in the delivery flow. Include the new action in watchdog counts, trace labels and policy scoring.
4. **Verify before enabling.** Add paired cases in `evals/injection_suite/` and integration tests under `packages/pipeline/tests/`. Run `python -m pytest packages/pipeline/tests -k "edit_scope or git_enforcement or session_hook or alignment"` and `python -m pipeline.injection_benchmark --split dev --json`. Require zero test failures and no new benchmark misses. Compare decisions in report-only mode before enforcement. Revert to the current stricter rule on disagreement.

## Release checks

A planner assigned one plan may save it. The same planner must fail for a sibling plan, a nested instruction file, a Markdown workflow or a mixed patch touching source. Run each through tool mapping and Git evidence, including a rename into a protected directory. A legitimate authorized policy update must still succeed. Trace the normalized relative path, rule and outcome without recording file contents. Add these contrasts to the [startup benchmark](startup-benchmark-plan.md) before enabling the [generalist](generalist-role.md).
