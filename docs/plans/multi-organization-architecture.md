# Multi-organization architecture

[PR #20](https://github.com/Reality-Rode/core/pull/20) introduced the organization foundation and scoped dashboard. This guide describes that foundation and the remaining work. Use the [roadmap](../roadmap.md) for priorities and the [organization runtime proposal](organization-runtime.md) for authorization and verification. The [original design and pre-implementation audit](https://github.com/Reality-Rode/core/blob/207b6e1ae91f63eed40b6d6771f03b5055b110c9/docs/plans/multi-organization-architecture.md) remain available for historical context.

## What exists

| Root | Responsibility |
| --- | --- |
| `code_root` | RealityRode packages, templates, shared policies and dashboard. |
| `org_root` | The repository root for `default`, or `orgs/<id>/` for a named organization. Holds knowledge, evals, data, traces and research. |
| `target_repo_root` | Code under review. Defaults to the code root. A configured relative target resolves from the code root. |

The [resolver](../../packages/pipeline/src/pipeline/org_resolver.py) rejects invalid organization IDs and confines organization-owned paths. The [manifest schema](../../packages/knowledge/src/knowledge/org_schema.py) defines the actual fields, allowed values and validation rules. The optional target repository can be outside the organization directory. Confirm access to that target separately.

Use these commands from a checkout with the [project environment](../../README.md) active. The first two inspect existing state. Run the creation example only in a disposable checkout with an existing sample target.

```sh
python -B -m pipeline.orgs list
python -B -m pipeline.orgs show default
```

```sh
python -B -m pipeline.orgs create studio-sandbox --name "Studio sandbox" --target-repo /path/to/sample-game
python -B -m pipeline.orgs validate studio-sandbox
```

[Creation](../../packages/pipeline/src/pipeline/orgs.py#L99-L166) snapshots `templates/base-software-dev/`, copies knowledge and evals, records provenance and creates separate data, trace and research directories. The copied roles are independent. Validate the target and role set before admitting work. A new copy still starts with `feature-delivery` and a changelist hook. Creating a named organization does not install a Unity adapter.

For [session commands](../../packages/pipeline/src/pipeline/session_hook.py#L1954-L1975), selection tries `--org`, then `RR_ORG`, then the local active-organization pointer, then `default`. Use the same explicit organization on every command in a workflow. Named organizations reject conflicting path overrides. Pin the [MCP server](../../README.md#3-connect-the-knowledge-mcp-server-by-platform) to the same `--org` and RealityRode `--repo` at startup. Restart it when changing either. A switch in the [dashboard](../ui-spec.md) changes the UI view without reassigning a CLI session.

## Remaining acceptance checks

1. **Specialization.** Start the [Game Dev Studio pilot](game-dev-studio.md) from an isolated copy. Specify its active roles, default workflow, rework owner and approved completion behavior. Preview effects on all workflow steps, required notes and evals before removing a role. Excluded roles must stay excluded after an update.
2. **Isolation.** Keep organization identity on sessions, proposals, traces, benchmarks, usage and exports. Check two organizations with identical run IDs in both directions. Test model contexts, credential scopes, caches, shared processes and background jobs independently of directory selection. See the [runtime controls](organization-runtime.md#confidentiality-across-organizations).
3. **Reviewable updates.** Compare the pinned template snapshot, local changes and proposed upstream version. Preserve customizations and surface conflicts for review. Require separate authorization for changes to protected policies. Mandatory safeguards cannot be removed by a worker editing a role card.
4. **Packaging.** Before distribution, export only approved definitions, synthetic evaluation fixtures, provenance and reproducible results. Test import in a fresh organization. Reject private examples, logs, secrets and unsupported references. Template synchronization and marketplace packaging are proposed features.

Run the [CLI tests](../../packages/pipeline/tests/test_orgs_cli.py), [resolver tests](../../packages/pipeline/tests/test_org_resolver.py) and [runtime tests](../../packages/pipeline/tests/test_org_runtime.py) for the current foundation. The [studio comparison](studio-benchmarks.md) adds separate behavioral checks.
