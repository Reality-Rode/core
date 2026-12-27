---
id: policy-native-delegation
type: policy
source: internal
owner: system
confidence: 0.95
effective_from: 2026-01-01
tags: [coordination, delegation]
---

When delegating work, prefer the originating platform's native sub-agent
interface when it is available and authorized. Pass the task, scope and
verification requirements to the child. Record the execution method accurately.
If the platform interface cannot be reached from the harness, report that
limitation before using an authorized fallback. Never claim a standalone
process is a native child.
