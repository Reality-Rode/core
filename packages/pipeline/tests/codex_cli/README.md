# Offline Codex tests

These tests run the real Codex CLI against a small server on localhost that returns scripted replies. They use a dummy key, a temporary home folder and no account. They show what Codex does with hooks and context, not how a real model would answer.

Install the version in [`cli-version.txt`](cli-version.txt), then run from `packages/pipeline` with the [package paths](../../../../README.md) set:

```bash
npm install --prefix <a scratch folder> @openai/codex@<version>
RR_CODEX_CLI=<path to codex> python -B -m pytest -q tests/codex_cli
```

Without that version the tests skip. CI sets `RR_REQUIRE_CODEX_CLI=1`, so there they fail instead. When you move the version, also change `TESTED_VERSION` in `codex_plugin.py`.

For an optional **live ChatGPT** run from `packages/pipeline`, use `python -B tests/codex_cli/natural_chats.py --checkout ../.. --auth ~/.codex/auth.json --output <report-folder>` with a trusted checkout and the pinned CLI. Add `--chats 1 4 --model MODEL --reasoning medium --timeout 300` to select chats and set seconds per message. Each chat uses a fresh studio and a temporary copy of the sign-in. The copy has no refresh token, so a run can't renew the sign-in and end your own. If the run reports that it isn't signed in, open Codex once to renew it, then start again. Treat the JSON and Markdown reports as private.
