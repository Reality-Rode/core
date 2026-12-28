# RealityRode Knowledge Package

Versioned knowledge, organization manifests and the MCP server.

The MCP server uses the pipeline package to resolve organization paths.
From `packages/knowledge`, run `pip install -e ".[test]" -e ../pipeline`
to install the server and its test dependencies.

See the [organization schema](src/knowledge/org_schema.py), [organization guide](../../docs/plans/multi-organization-architecture.md) and [MCP setup](../../README.md#3-connect-the-knowledge-mcp-server-by-platform).
