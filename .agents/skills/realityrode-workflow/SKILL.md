---
name: realityrode-workflow
description: Preview and operate an explicitly selected RealityRode managed workflow through its shared controller.
---

# RealityRode workflow

Use the RealityRode controller for workflow discovery and run operations. Do not duplicate role or policy definitions here; the selected workflow and organization catalog are authoritative.

## Entry rule

For a feature request, preview the available workflow before work begins. A plain-language request to use a managed workflow and explicit invocation of this skill both use the same preview command and controller as direct CLI use:

```powershell
python -m pipeline.session_hook workflow preview --task "<task>" --workflow feature-delivery-v2
```

Review the returned workflow, selection reason, roles, required policies, exclusive paths, communication edges, and plan-only status. If selection is ambiguous, show the returned candidates and wait for the user to choose. Never infer approval from a preview. The v2 definition is opt-in and does not replace the unversioned legacy workflow.

## Start and inspect

After the preview is accepted, start the managed run with a unique root session ID:

```powershell
python -m pipeline.session_hook workflow start --run "<root-session-id>" --task "<task>" --workflow feature-delivery-v2
python -m pipeline.session_hook workflow inspect --run "<root-session-id>"
```

Use the same controller operations for dispatch, assignment, result submission, rejection, messaging, resume, and completion. Pass only fields accepted by the CLI contract. Each attempt uses the assignment returned by the controller; never switch roles or edit paths manually to bypass it. In linear mode, a rejection names the exact submission and returns to its author with a fresh attempt. Questions are allowed only on declared edges and never change stage ownership.

For requests that do not select v2, preserve the established unversioned admission and handoff behavior. A direct CLI caller faces the same controller checks as a skill caller.
