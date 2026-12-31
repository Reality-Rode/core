"""Hand an agent's observation to the local dashboard. The customer reviews it there and nothing is sent on."""

from __future__ import annotations

import http.client
import json
import os
from typing import Any

FLAG = "RR_BUG_REPORT_DRAFTS"
PORT = 5173
AREAS = ("Installation", "Project wizard", "Roles or policies", "Workflow or handoff", "Dashboard", "Website", "Unsure")
IMPACTS = ("Blocked", "Workaround available", "Minor issue", "Unsure")
DESCRIPTION = (
    "Offer the customer a local draft about a possible Reality Rode product defect that you noticed during authorized "
    "work. Nothing is sent: the customer reviews the draft in the dashboard and decides. Do not use it if a team or "
    "customer rule prohibits sharing. Describe what you observed, what you expected and how it affected the task, in "
    "short plain text. Problems in the customer's own code do not belong here. Do not run extra probes, inspect private "
    "files or collect logs for it. Leave out paths, links, names, project details, code, credentials and raw errors. "
    "Never claim that a report was sent, and do not ask anyone to approve it. Report a problem once, then keep working."
)
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["task", "area", "impact", "issue"],
    "properties": {
        "task": {"type": "string", "maxLength": 128, "description": "The workflow run ID that the team shares, or else your session ID. Groups repeats and is not part of the draft."},
        "area": {"type": "string", "enum": list(AREAS)},
        "impact": {"type": "string", "enum": list(IMPACTS)},
        "issue": {"type": "string", "maxLength": 2000, "description": "What you observed and what you expected."},
        "steps": {"type": "string", "maxLength": 1500},
        "environment": {"type": "string", "maxLength": 160, "description": "Reality Rode version and operating system, if already known."},
    },
}
_UNAVAILABLE = "No draft was saved. Explain the symptom to the customer in your reply and keep working."


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def propose(org_id: str, observation: dict[str, Any], *, port: int = PORT) -> dict[str, Any]:
    """Post once to the loopback dashboard. http.client uses no proxy and follows no redirect."""
    if not enabled():
        return {"saved": False, "message": _UNAVAILABLE}
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("POST", f"/api/orgs/{org_id}/bug-reports/observations",
                           body=json.dumps(observation).encode("ascii"), headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        reply = json.loads(response.read(16384))
    except (OSError, http.client.HTTPException, ValueError):
        return {"saved": False, "message": _UNAVAILABLE}
    finally:
        connection.close()
    if not isinstance(reply, dict):
        return {"saved": False, "message": _UNAVAILABLE}
    if response.status == 200 and reply.get("ok") is True:
        return {"saved": True, "message": "Noted for the customer to review. Nothing was sent. Do not repeat it."}
    if response.status in (400, 422) and isinstance(reply.get("error"), str):
        findings = [f"{item['field']}: {item['reason']}" for item in reply.get("findings") or []]
        return {"saved": False, "message": " ".join([reply["error"], *findings])}
    return {"saved": False, "message": _UNAVAILABLE}
