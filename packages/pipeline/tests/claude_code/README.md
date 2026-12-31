# Offline Claude Code tests

These tests run the real Claude Code CLI against a small server on localhost that returns scripted replies. They use a dummy key, a temporary home folder and no account. Any other host the CLI tries to reach is refused and recorded, and the tests fail if that happens.

They show what Claude Code does with hooks, tools and context. They cannot show how a real model would answer.

## Run them

Install the version in [`cli-version.txt`](cli-version.txt), then run from `packages/pipeline` with the [package paths](../../../../README.md) set:

```bash
npm install --prefix <a scratch folder> @anthropic-ai/claude-code@<version>
RR_CLAUDE_CLI=<path to claude> python -B -m pytest -q tests/claude_code
```

Without that version the CLI tests skip and the fast tests still run.

| Variable | Effect |
| --- | --- |
| `RR_CLAUDE_CLI` | Path to the CLI. The default is `claude` on `PATH`. |
| `RR_REQUIRE_CLAUDE_CLI=1` | Fail instead of skipping. CI sets this. |
| `RR_CLAUDE_CLI_ANY_VERSION=1` | Accept another version. The non-blocking CI job sets this. |
| `RR_UPDATE_HOOK_INPUTS=1` | Rewrite the samples in `hook_inputs`. |

## Add a test

Put CLI tests in this folder so they can import `claude_rig`. A script is a function that takes one captured request and returns the reply. To report token use, return the reply and a `usage` object together.

- `run.reached_model(text)` checks that text was in a request to the model.
- `space.add_probe(event, reply)` registers a hook that logs its input, and `space.fired(event)` returns those inputs.
- Check the file system for "this file was not written", and `request.result(call_id)` for what Claude was told.

`hook_inputs` holds one sanitized input per hook event for unit tests that don't need the CLI.

The [`isolation`](isolation) folder holds the experiments behind the [managed workflow study](../../../../docs/plans/claude-isolation.md).

## Move the pinned version

Change `cli-version.txt`, run once with `RR_UPDATE_HOOK_INPUTS=1`, then review the changes to the samples.

## Behavior to know about

Seen with the pinned version:

- Subagents run in the background by default. The main agent's `Stop` can fire while one is still working.
- When a background subagent finishes, `UserPromptSubmit` fires with a `<task-notification>` prompt that no person typed. Do not treat every prompt as a new task.
- `onFailure: "block"` stops a call when its hook crashes, times out or returns JSON with the wrong fields. Text that is not JSON counts as success, so a policy hook must print nothing but its reply.
- A hook that answers `ask` blocks the call in every permission mode when nobody can answer, including `bypassPermissions`.
- Hooks run in parallel. On Windows, appending to one shared file from several hooks can lose entries.
- The CLI does not load `CLAUDE.md` or `AGENTS.md` for a project inside Claude Code's own temporary folder. If an instruction test fails when you run it from a Claude session, set pytest's `--basetemp` to another folder.
