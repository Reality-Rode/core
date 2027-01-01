# Token use of Claude Code sessions

RealityRode can show how many tokens a Claude Code session used, estimate its price and warn when a conversation grows too large. Without the setup below, usage shows as unavailable, never as zero.

This part is optional and new. Try it for a few sessions before you rely on it.

## Set it up with questions

`/realityrode:repair` lists what is missing and asks before each change. Without the plugin, run the same command in a terminal. For another organization, replace `default`.

```bash
python integrations/claude-code/realityrode.py --org=default repair
```

It can make three changes, and you can agree to each one separately:

- **settings** adds only the missing lines to your personal Claude Code settings and keeps a copy of the old file. It leaves telemetry alone that already goes somewhere else.
- **receiver** starts the receiver in the background.
- **autostart** lets the receiver start by itself when a session of this organization begins and no receiver is running.

If the command cannot ask, it changes nothing. `--stop` stops the receiver and turns autostart off. The steps below do the same by hand.

## Measure daily sessions

Claude Code can send a short report for each model request to a program on the same computer. RealityRode's receiver listens only on `127.0.0.1`. It saves token counts, model, session ID, agent ID and time, and drops everything else, including your email address. Prompts, replies and tool content stay off.

1. Set the [package paths](../README.md), then start the receiver from the RealityRode checkout and leave it running:

   ```bash
   python -m pipeline.claude_usage receive
   ```

2. Print the settings, and add them to the `env` section of your personal Claude Code settings, `~/.claude/settings.json`. Claude Code ignores them in a project's settings.

   ```bash
   python -m pipeline.claude_usage settings
   ```

3. Start a new Claude Code session in a project that uses the RealityRode hooks.
4. Send a message, then run `/realityrode:check`. Its `Token use` line names any missing setting, a receiver that is not running or one that serves another organization. It cannot see settings that your administrator manages. A receiver started before this check existed must be restarted once.

If you admit sessions by hand instead of using the plugin, name the Claude Code session, so that its use belongs to the task. Then run the check from that session. It accepts the missing plugin, but no hook checks the edits.

```bash
python -m pipeline.session_hook --org <organization-id> admit --session <session> --task "<task>" --auto-role --claude-session "$CLAUDE_CODE_SESSION_ID"
python integrations/claude-code/realityrode.py --org=<organization-id> doctor --project <project-folder>
```

In PowerShell, use `$env:CLAUDE_CODE_SESSION_ID`.

One receiver saves every session on the computer to one organization. Sessions of other organizations then show as unavailable. For another organization, put `--org <organization-id>` before `receive`. Use `--port` with both commands if port 4319 is taken. If your administrator sends Claude Code telemetry elsewhere, these settings may have no effect.

To stop, remove the settings and stop the receiver. If the receiver is not running, Claude Code works as usual and those requests are not counted.

## Name a feature

When you start a session by hand, use `--feature` to group its work on the Projects page. Add `--new-feature` the first time.

```bash
python -m pipeline.session_hook admit --session settler-1 --task "Plan the character" --feature "Settler character" --new-feature
```

Later sessions can use the same name or ID. Run `python -m pipeline.session_hook features` to find an ID. If a hook already started the session, use `feature --session <id> --feature <name>` instead of `admit`.

## Measure a scripted run

A `claude -p` run reports its own totals. Save them without a receiver:

```bash
claude -p "<task>" --output-format json | python -m pipeline.claude_usage result
```

The result covers the whole session, including subagents, but cannot separate them. If the receiver has the same requests, its more detailed records are used and nothing counts twice.

## Read the numbers

- **Input** includes tokens read from a cache and written to one. Claude reports these separately, and RealityRode adds them.
- **Cost** is an estimate from Anthropic's public API prices. A Claude subscription does not charge this amount for a session. The cost is unknown for fast mode, for other providers, when a cache price is missing and for models whose long prompts cost more, once a prompt passes that limit.
- **Reasoning** tokens are not reported for each request.
- **Subagents** have their own row. The workflow's total includes each one once. Agents that were not admitted count toward the main session. So do all subagents before Claude Code 2.1.310, which does not report their IDs.
- Requests made while the receiver was off are missing, and the total does not show that.
- The counts stay in `claude-usage` in the organization's data folder until you delete them.

## Watchdog

The hooks compare the latest request's size with the workflow's limits after each tool call and prompt. Claude and you see a warning once when a limit is passed. At the reset limit, run `/compact`. RealityRode then clears the warning. Because reports arrive about a second late, the warning can come one or two steps after the limit.
