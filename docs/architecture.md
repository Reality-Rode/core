# RealityRode architecture today

Use the [roadmap](roadmap.md) for delivery order and the [organization runtime proposal](plans/organization-runtime.md) for the future authorization, recovery and verification model. This page describes the existing software harness.

## From a task to a recorded result

1. **Select an organization.** The [resolver](plans/multi-organization-architecture.md) separates the code checkout, organization files and target project. The default organization uses the root knowledge and evals.
2. **Admit a session.** The [session hook](../packages/pipeline/src/pipeline/session_hook.py) loads workflow steps, suggests a role and calls the [injector](../packages/pipeline/src/pipeline/injector.py). The agent receives required instructions, a contract and forbidden actions. A provider hint alone does not run a model.
3. **Work and hand off.** The host executes actions. The hook records turn evidence, compares actions with the role, checks Git changes when enabled, and handles workflow progression and rework. These checks can detect violations after a write. They do not mediate every external operation.
4. **Measure.** The [evaluation harness](../packages/harness/src/harness/runner.py) supports fault injection, repeated runs and result checks against a supplied record. Its default judge is a stub. The [pipeline gate](../packages/pipeline/src/pipeline/ci_gate.py) exercises policy examples and the deterministic injection suite.
5. **Inspect and improve.** [Dashboard export](../packages/pipeline/src/pipeline/export_ui.py) writes snapshots from evaluations and recorded runs. The [dashboard](ui-spec.md) includes local authoring and workflow views. Review [proposals](../packages/pipeline/src/pipeline/authoring.py) before promoting changes and check the next run.

## Boundaries to keep in mind

- The [knowledge server](../packages/knowledge/src/knowledge/mcp_server.py) exposes organization context. Git versions definitions. Keep session history, confidential assets and provider credentials out of shared definitions.
- Local [runtime tracing](../packages/runtime/README.md) and [secret redaction](../packages/pipeline/src/pipeline/redaction.py) serve different purposes. Neither proves that every data destination is authorized.
- [Metrics](metrics.md) distinguish fixture checks, recorded passes and independent outcomes. [Baseline thresholds](baselines.md) apply to specific datasets.
- [Game Dev Studio](plans/game-dev-studio.md) has a supervised seven-role workflow and a Unity build and replay pilot. [Engineering](../knowledge/workflows/feature-delivery.md) remains the comparison team for the [blind trials](plans/studio-benchmarks.md).
- [Organization Manager](organization-manager.md) is built into Studio independently of team delivery steps. An unassigned chat can draft text. Inspecting team definitions or staging proposals from chat requires an assigned external project folder. The owner reviews staged changes in Studio.
- The [review ledger](review-ledger.md) and [managed review decisions](managed-reviews.md) feed [pass-back metrics](metrics.md#review-pass-backs). Keep [replay cases](review-cases.md) private and separate experiments from live requests.
