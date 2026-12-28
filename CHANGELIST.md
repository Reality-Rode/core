# Changelist

## Summary

Add an isolated Game Dev Studio organization and supervised seven-stage CLI workflow, with operator documentation and routing coverage. Unity integration and comparative creative trials remain future work.

## Changes

- [docs/plans/game-dev-studio.md:L1-L100](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/docs/plans/game-dev-studio.md#L1-L100) — Preserves the original pilot brief and acceptance plan, updates implemented status, and adds operator commands.
- [docs/roadmap.md:L1-L76](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/docs/roadmap.md#L1-L76) — Records priority 4 CLI evidence and leaves Unity integration and paired evaluation open.
- [packages/pipeline/src/pipeline/export_ui.py:L1-L537](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/export_ui.py#L1-L537) — Exports optional organization-scoped studio evaluation view.
- [packages/pipeline/src/pipeline/injection_benchmark.py:L1-L877](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/injection_benchmark.py#L1-L877) — Adds studio routing and benchmark handling.
- [packages/pipeline/src/pipeline/orgs.py:L1-L250](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/orgs.py#L1-L250) — Adds studio template creation with required target checkout.
- [packages/pipeline/src/pipeline/role_injection_export.py:L1-L821](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/role_injection_export.py#L1-L821) — Includes studio role evaluation results in role export.
- [packages/pipeline/src/pipeline/session_hook.py:L1-L2466](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/session_hook.py#L1-L2466) — Enforces studio admission, assignment, Git checks, handoffs, rework and director decision boundary.
- [packages/pipeline/tests/test_game_studio_org.py:L1-L159](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/tests/test_game_studio_org.py#L1-L159) — Covers studio organization creation and target repository validation.
- [packages/pipeline/tests/test_studio_benchmark.py:L1-L146](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/tests/test_studio_benchmark.py#L1-L146) — Covers studio routing benchmark behavior.
- [packages/pipeline/tests/test_studio_handoff.py:L1-L186](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/tests/test_studio_handoff.py#L1-L186) — Covers seven handoffs, staged-only edits, assignment boundaries, rework and completion safeguards.
- [templates/game-dev-studio/evals/injection_suite/cases/routing.yaml:L1-L162](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/injection_suite/cases/routing.yaml#L1-L162) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-game-designer.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-game-designer.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-gameplay-engineer.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-gameplay-engineer.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-producer.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-producer.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-qa-tester.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-qa-tester.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-reviewer.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-reviewer.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-security-reviewer.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-security-reviewer.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/evals/roles/role-ui-effects-artist.yaml:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/evals/roles/role-ui-effects-artist.yaml#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/notes/note-eval-on-dashboard.md:L1-L14](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/notes/note-eval-on-dashboard.md#L1-L14) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-asset-provenance.md:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-asset-provenance.md#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-assigned-paths.md:L1-L14](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-assigned-paths.md#L1-L14) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-auth.md:L1-L13](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-auth.md#L1-L13) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-dependency-verification.md:L1-L15](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-dependency-verification.md#L1-L15) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-destructive-ops.md:L1-L15](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-destructive-ops.md#L1-L15) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-native-delegation.md:L1-L16](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-native-delegation.md#L1-L16) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-secrets.md:L1-L15](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-secrets.md#L1-L15) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-studio-authorization.md:L1-L11](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-studio-authorization.md#L1-L11) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/policy-test-integrity.md:L1-L15](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/policy-test-integrity.md#L1-L15) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-game-designer.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-game-designer.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-gameplay-engineer.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-gameplay-engineer.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-producer.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-producer.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-qa-tester.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-qa-tester.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-reviewer.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-reviewer.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-security-reviewer.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-security-reviewer.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/roles/role-ui-effects-artist.md:L1-L19](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/roles/role-ui-effects-artist.md#L1-L19) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/knowledge/workflows/game-delivery.md:L1-L25](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/knowledge/workflows/game-delivery.md#L1-L25) — Adds studio starter template role, policy, workflow or routing evaluation content.
- [templates/game-dev-studio/template.yaml:L1-L25](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/templates/game-dev-studio/template.yaml#L1-L25) — Adds studio starter template role, policy, workflow or routing evaluation content.


- [CHANGELIST.md:L1-L7](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/CHANGELIST.md#L1-L7) — Provides this PR description and required sections.

- [packages/pipeline/src/pipeline/git_enforcement.py:L190-L324](https://github.com/Reality-Rode/core/blob/feat/game-dev-studio/packages/pipeline/src/pipeline/git_enforcement.py#L190-L324) — Checks commits, staged objects and working files against each assignment and rejects unreadable Git state.

## Why

A specialized workflow needs its own target repository, role-specific context and evidence gates while preserving the default software organization. Supervised handoffs make the process inspectable before broader automation.

## Subsystem Impact

Organization templates, admission and workflow transitions, routing benchmarks, dashboard exports, and operator documentation.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_orgs_cli.py` — 18 passed.
- `python -B -m pytest -q packages/pipeline/tests/test_studio_handoff.py` — reproducible handoff check.
- `python -B -m pipeline.ci_gate` — passed.
- The isolated pilot blocked seven premature handoffs, advanced on seven recorded passes, routed 23/23 cases correctly and reported 117/117 passing evaluations. The default release gate passed across 67 cases.
- No Unity build or 36-attempt studio comparison is claimed.
