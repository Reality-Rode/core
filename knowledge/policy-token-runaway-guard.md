---
id: policy-token-runaway-guard
type: policy
source: internal
owner: system
confidence: 0.95
effective_from: 2026-12-27
effective_to: null
supersedes: null
tags:
- watchdog
---

Agents must monitor context growth and repeated or circular work. Warn at 100,000 context tokens, on forked or inherited history, or on a single-turn increase of at least 50,000 tokens. Stop and reset or compact the context at 150,000 tokens, after repeated identical tool calls, after circular file edits, or after excessive API fan-out. A deterministic stop remains latched until the context has been compacted and the reset is explicitly acknowledged with `watchdog --ack-reset`. The monitor may keep or raise the deterministic severity and must never lower it. Store only redacted, minimal telemetry; never store raw tool arguments, file contents, secrets, or full transcripts. Never record unavailable token measurements as zero; mark them as missing.
