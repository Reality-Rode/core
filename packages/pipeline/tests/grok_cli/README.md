# Offline Grok Build tests

These tests run the real Grok Build CLI against a small server on localhost that returns scripted replies. They use a dummy key, a temporary home folder and no account. They show what Grok Build does with hooks and context, not how a real model would answer. They cover `grok -p` only, not the full-screen terminal or the desktop app.

Install the version in [`cli-version.txt`](cli-version.txt), then run from `packages/pipeline` with the [package paths](../../../../README.md) set:

```bash
npm install --global @xai-official/grok@<version>
python -B -m pytest -q tests/grok_cli
```

To use a program that is not on the PATH, set `RR_GROK_CLI` to it. Without that version the tests skip. CI sets `RR_REQUIRE_GROK_CLI=1`, so there they fail instead. When you move the version, also change `TESTED_VERSION` in `grok_plugin.py`.
