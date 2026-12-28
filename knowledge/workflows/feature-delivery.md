---
id: feature-delivery
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags:
- workflow
steps:
- role-planner
- role-coordinator
- role-implementer
- role-tester
- role-reviewer
- role-security-reviewer
watchdog:
  role: role-monitor
  cadence_turns: 5
  token_warn: 100000
  token_limit: 150000
on_complete:
  hook: pr-changelist
  changelist: CHANGELIST.md
  base: main
  protected_branches: [main, master, exp/staging]
---

The unversioned feature delivery workflow preserves the established six-role legacy sequence. Each /handoff carries the prior step's output forward. Existing legacy sessions follow legacy admission and rework behavior. For new managed runs, explicitly select and preview `feature-delivery-v2`; its controller routes a rejection of an exact submission to that submission's author in a fresh attempt. Do not use a manual `/role` switch to route a managed rejection.
