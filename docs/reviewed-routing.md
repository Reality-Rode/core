# Independently reviewed tasks

Use this runner for bounded text or JSON deliverables, including proposed patches
that a trusted local checker can evaluate. It never applies model output to the
checkout. The normal session hook still supports manual work and legacy clients.
Its optional --outcome flag records passed, failed or unknown separately from
policy compliance. A failed outcome blocks handoff until a passing rerun.
A legacy pass with unknown outcome means only that the policy checks passed.

## Reproduce the dashboard audit

Run from core in PowerShell with a signed-in Codex CLI. Use a quiet checkout.
Other edits during a run can trigger the session's Git policy. The following
example sends only row numbers and truncated ID prefixes to the model. Inspect
your input for confidential data before submitting it.

```powershell
$py = '.\.venv\Scripts\python.exe'
New-Item -ItemType Directory -Force data/experiments | Out-Null
& $py -B -m pipeline.export_ui
& $py -B -c "import json,pathlib; p=pathlib.Path; rows=json.loads(p('dashboard/public/data/evals.json').read_text(encoding='utf8')); p('data/experiments/indexed.json').write_text(json.dumps([[i,(r.get('task_id') or '').strip()[:3]] for i,r in enumerate(rows,1)]))"
& $py -B -m pipeline.routing --task 'List the row numbers with blank task IDs in these [row number, task ID prefix] pairs. Return only a JSON array of their one-based row numbers in ascending order.' --input data/experiments/indexed.json --verifier evals/verify_indexed.py --compare
& $py -B -m pipeline.export_ui
```

Open /economics. Omit --compare for normal work. A control repeats the task
with high reasoning and a separate extra-high review. Each arm can spend up to
three worker calls and three reviews. Use --model to select a Codex model that
supports all four effort levels. All calls use separate ephemeral read-only
threads. The recorded tier is the requested effort, not a provider attestation.
Risk keywords take precedence over simple extraction. Unknown tasks start at
medium. Two rejected attempts raise effort one tier. A third rejection blocks
the run. A CLI failure is an error and usage can be incomplete.

Only use operator-trusted verifier scripts. They run with local Python permissions,
receive JSON with input and answer on stdin and must exit zero to pass. Keep
stdout concise and safe for the dashboard. Never execute the answer as code.
Approval requires a separate review thread, an explicit positive decision and
a matching SHA-256 digest. Re-exporting detects changes to accepted artifacts.
Local records are editable and assume a trusted operator.

Private receipts and .txt artifacts live under data/experiments/routing.
The dashboard exports metadata, verification summaries and reviewer reasons.
Only completed pairs contribute to savings. Cached input is already part of
input and reasoning is already part of output. A negative saving means extra
tokens. For estimated dollar costs, optionally supply data/routing-prices.json
keyed by model with numeric input, cached and output prices per million tokens.
Use actual contracted rates. No pricing is assumed. Review time, latency and
escaped defects require separate evidence.

The local dashboard refreshes OpenAI standard short-context API list prices
from the official pricing page at startup and at most daily while running.
These are API-equivalent estimates, not subscription charges. Cached published
rates remain available offline. Historical runs use the latest available rates.
Every organization uses these published prices. Prices in `data/routing-prices.json`
apply only to the organization whose `data` folder holds the file. They are
never mixed with published prices. For Claude models, also give `cache_write_5m` and
`cache_write_1h`, or the cost of a session that writes to the cache stays unknown.
Add `max_prompt` if your price stops at a prompt length. Without it, the price applies to every prompt.
OpenRouter catalog pricing is also refreshed daily for exact model IDs with
published cache-read prices. These are OpenRouter prices, not necessarily the
direct provider's rates. Pricing matches the recorded provider and model.
Direct Anthropic and Google text API rates are refreshed from their published
pricing pages. Models absent from the tables remain unpriced. Rates assume
standard text, short context and cache reads. Cache writes, service tiers,
long contexts, multimodal tokens and historical changes can differ.
Other providers require an adapter or provider-specific override.
Use keys such as `openrouter/anthropic/model`
or `openai/model` for provider-specific overrides.

Optionally create `data/routing-prices.json` with the actual USD prices per million
tokens for each model. Replace the illustrative numbers below with your
contracted prices and the model name from the token ledger.

```json
{
  "model-name": {"input": 1.00, "cached": 0.10, "output": 5.00}
}
```

Refresh the dashboard after saving. Estimates apply the configured rates to
all recorded usage, including historical runs, and do not include fees,
subscription charges, taxes or other provider adjustments. Completed matched
controls and routed runs must all have rates to calculate dollar savings.

## Batch small checks

For 2–8 independent inputs sharing one low-risk instruction, role, trust boundary
and verifier, pass --batch with a JSON array of inputs (16,000 serialized
characters maximum). The worker returns an ordered array of JSON results.
The verifier checks each result separately. A missing or failing item blocks
the whole batch. One independent reviewer checks the complete batch and a
rejection retries the whole batch. Use separate runs for unrelated tasks.

With --batch --compare, each original input also runs separately with full
context, the same initial worker and review tiers, and the same checker.
Savings require every control and the batch to complete. The comparison measures
both batching and context reduction. It does not isolate either effect.

From core, after preparing indexed.json as above, run:

```powershell
& $py -B -c "import json,pathlib; p=pathlib.Path('data/experiments/indexed.json'); d=json.loads(p.read_text()); n=(len(d)+2)//3; p.with_name('shards.json').write_text(json.dumps([d[i:i+n] for i in range(0,len(d),n)]))"
& $py -B -m pipeline.routing --task 'List the row numbers with blank task IDs in these [row number, task ID prefix] pairs. Return only a JSON array of their one-based row numbers in ascending order.' --input data/experiments/shards.json --verifier evals/verify_indexed.py --batch --compare
& $py -B -m pipeline.export_ui
```

Compact calls omit app, plugin, shell and subagent tools in the child CLI,
remove role catalog metadata and omitted-note lists, and preserve policy bodies
and constraints. Pack sizes are characters. Token counts come from CLI usage.

## Token ledger

The Economics page reads /data/usage.json. Direct Codex usage comes from local
rollout metadata and cumulative counter differences between task boundaries.
A direct turn shared by several sessions counts once. Select the turn to see
linked routed worker and reviewer threads, including retries and controls.
Input includes cache hits. Output includes reasoning. Repeated context on each
model call can produce large totals. These are token volumes, not invoice amounts.

The dashboard polls while open. Live counts become final after Codex writes
task_complete and the next refresh reads it. Static exports are snapshots.
The [session hook](../packages/pipeline/src/pipeline/session_hook.py#L1303-L1306) marks missing usage as unavailable. That alone does not block an otherwise valid handoff. Missing usage cannot establish cost savings. The reviewed runner separately validates its own [worker receipts](../packages/pipeline/src/pipeline/routing.py#L58-L81).
Earlier sessions cannot always be attributed to their corresponding direct turns.

Discovery covers persisted Codex logs starting in this workspace and child
directories, plus the primary checkout's routed receipts. Unrelated workspaces
are excluded. Ephemeral calls outside the runner cannot be recovered.
Only usage metadata is cached in data/experiments/usage. The live dashboard keeps
the token counts of Codex logs there, in logs.json, and reads only new or grown
logs again. An organization's file covers every log of the checkouts it reads, so it
can hold turn IDs and counts of other organizations that share them, but no content.
Deleting it is safe. Never publish local
ledger data or session logs. Treat dashboard access as access to usage metadata.

## Native Codex handoff

For a host with native Codex sub-agent tools, start a handoff with
`python -m pipeline.native_handoff start --task <task> --input <json> --verifier <script>`.
Run `prompt --run <id>`, pass its instructions to a new native child, then run
`submit-worker --run <id> --agent /root/<worker-name>`. For the review, run
`prompt --run <id>` again, spawn an independent native child with the review
instructions, and run `submit-review --run <id> --agent /root/<reviewer-name>`.
The CLI reads each child's final message and usage from its local session log,
checks parent ownership, verifies the artifact and requires an independent review.
The host must dispatch the children. This first version blocks on failed checks
or rejected review and does not automatically retry. Native children inherit
host-selected model and reasoning settings. Tier labels in routing are advisory.
