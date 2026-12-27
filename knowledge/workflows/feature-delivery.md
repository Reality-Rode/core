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

The feature delivery workflow sequences six roles: role-planner, role-coordinator, role-implementer, role-tester, role-reviewer, and role-security-reviewer. Each /handoff carries the prior step's output forward to the next role. If the tester, reviewer, or security reviewer fails or blocks, the session returns to role-implementer (via /role role-implementer) to fix the reported issues before re-running verification. It maintains separation of concerns throughout delivery.
