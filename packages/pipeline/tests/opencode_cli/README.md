# Offline OpenCode tests

These tests run the real OpenCode CLI against a small server on localhost that returns scripted replies. They use a dummy key, a temporary home folder and no account. They show what OpenCode does with hooks and context, not how a real model would answer.

Install the version in [`cli-version.txt`](cli-version.txt), then run from `packages/pipeline` with the [package paths](../../../../README.md) set:

```bash
npm install --prefix <a scratch folder> opencode-ai@<version>
RR_OPENCODE_CLI=<path to opencode> python -B -m pytest -q tests/opencode_cli
```

Without that version the tests skip. CI sets `RR_REQUIRE_OPENCODE_CLI=1`, so there they fail instead. When you move the version, also change `TESTED_VERSION` in `opencode_plugin.py`.
