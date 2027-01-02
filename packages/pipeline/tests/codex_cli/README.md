# Offline Codex tests

These tests run the real Codex CLI against a small server on localhost that returns scripted replies. They use a dummy key, a temporary home folder and no account. They show what Codex does with hooks and context, not how a real model would answer.

Install the version in [`cli-version.txt`](cli-version.txt), then run from `packages/pipeline` with the [package paths](../../../../README.md) set:

```bash
npm install --prefix <a scratch folder> @openai/codex@<version>
RR_CODEX_CLI=<path to codex> python -B -m pytest -q tests/codex_cli
```

Without that version the tests skip. CI sets `RR_REQUIRE_CODEX_CLI=1`, so there they fail instead. When you move the version, also change `TESTED_VERSION` in `codex_plugin.py`.

## Studio conversations without the CLI

Run `python -B -m pytest -q tests/test_natural_chats.py` from `packages/pipeline` with the same package paths. The 13 scenarios send synthetic prompts and proposed tool calls directly to the Codex hook in a temporary game studio. They check role changes, routine reads, numbered folder approvals and denied edits. The approval reply is fixed in the test. No model selects tools or writes replies, and the proposed shell commands and patches never run.
