# realityrode-runtime

Hello-world agent using OpenAI Agents SDK with custom tracing and telemetry export.

## Quick start

```bash
cd packages/runtime
pip install -e ".[dev]"
python -c "import asyncio; from realityrode_runtime.hello import run_hello_world; print(asyncio.run(run_hello_world(use_stub=True)))"
```

The example explicitly uses the stub. Running `python -m realityrode_runtime.hello` can call a live model when credentials are configured. Use the [workspace installation](../../README.md) for the knowledge and pipeline packages.

Run the tests from this directory.

```bash
pytest
```

## CI

GitHub Actions runs tests with stub mode (no OpenAI key required).

## Tracing

The [local processor](src/realityrode_runtime/tracing.py) writes trace and span events under `traces/`. Adding a processor does not replace other [SDK exporters](https://openai.github.io/openai-agents-python/tracing/). Use synthetic inputs. See the [proposed isolation controls](../../docs/plans/organization-runtime.md#confidentiality-across-organizations) before using confidential data.

## Telemetry

Simple Exporter interface with LocalFileExporter backend.
