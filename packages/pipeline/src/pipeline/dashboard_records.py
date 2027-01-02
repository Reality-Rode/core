"""Fixed descriptions and scoped public references for dashboard records."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import re
from typing import Any

from .org_resolver import validate_slug
from .redaction import redact_text

_AGENT_TITLES = {
    "role-reviewer": "Code reviewer",
    "role-security-reviewer": "Security reviewer",
    "role-implementer": "Implementer",
    "role-planner": "Planner",
    "role-tester": "Tester",
    "role-coordinator": "Coordinator",
    "role-researcher": "Researcher",
    "feature-delivery": "Feature delivery",
    "session-enforcement": "Session enforcement",
    "workflow-complete": "Workflow completion",
}

_SOURCE_DESCRIPTIONS = {
    "review-replay": ("Review replay", "Test the behavior behind a review finding using an independent checker."),
    "role_check": ("Role and rule check", "Check how the system applies instructions or role limits."),
    "live_run": ("Recorded run", "Record whether the run met the pipeline's recorded checks."),
    "completion": ("Workflow completion", "Record a workflow completion marker."),
    "verification": ("Verification control", "Check how the system handles independent verification."),
    "startup": ("Startup check", "Check how a startup request is screened."),
    "playtest": ("Supervised playtest", "Check a supervised replay against its recorded criteria."),
    "studio": ("Studio control", "Check how evaluation receipts and evidence are handled."),
    "recovery": ("Workflow recovery control", "Check how progress is recovered after an interruption."),
    "memory": ("Saved preference control", "Check how saved preferences are handled."),
    "approval": ("Approval control", "Check how action approval limits are enforced."),
    "shadowing": ("Shadowing control", "Check how a practice scenario responds to the owner's choices."),
    "portability": ("Cross-industry check", "Check whether a delivery workflow remains portable across industries."),
    "trial": ("Trial evidence check", "Test how the comparison handles synthetic evidence. Private project results stay local."),
    "unknown": ("Unclassified record", "This record has no recognized source."),
}

# Use a producer's identifier only when its source has an existing public namespace.
_PUBLIC_IDS = {
    "role_check": re.compile(r"injector-[A-Za-z0-9][A-Za-z0-9-]{0,180}"),
    "live_run": re.compile(r"run-[A-Za-z0-9._-]{1,180}-[0-9]+"),
    "completion": re.compile(r"run-[A-Za-z0-9._-]{1,180}-[0-9]+"),
}
_EVENT_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")

_VERIFICATION_PURPOSES = {
    "Fresh write verifies": "Confirm that a fresh write can be independently verified.",
    "No-op cannot reuse a prior write": "Check that an unchanged result cannot reuse a previous successful write.",
    "Stale revision stays unverified": "Check that evidence for an earlier revision cannot verify the current revision.",
    "Intake without a run stays visible": "Check that a registered job remains visible when its run is missing.",
}

_CONTROL_DESCRIPTIONS = {
    "playtest": {
        "Studio Dash supervised replay": ("Studio Dash supervised replay", "Check the latest supervised replay against its expected behavior."),
    },
    "studio": {
        "studio-clean-pair": ("Complete comparison evidence", "Check that complete, current evidence allows a comparison to be reviewed."),
        "studio-stale-receipts": ("Stale evaluation receipts", "Check that receipts from an earlier attempt cannot verify a new attempt."),
        "studio-incomplete-evidence": ("Incomplete comparison evidence", "Check that a comparison stays pending when evidence is missing."),
        "studio-check-vetoes": ("Failed checks block recommendations", "Check that a failed required check blocks a recommendation."),
        "studio-duplicate-delivery": ("Duplicate evidence delivery", "Check that a duplicate receipt is rejected."),
        "studio-invalid-judgment": ("Invalid comparison judgments", "Check that duplicate, missing or unbound judgments are rejected."),
        "studio-exhausted-attempt": ("Time and cost limits", "Check that attempts which exceed their limits block recommendations."),
        "studio-interrupted-pair": ("Interrupted comparison", "Check that an outage leaves the comparison pending."),
    },
    "memory": {
        "creative-memory-scope-isolation": ("Keeping preferences in scope", "Check that a saved preference is available only in its approved scope."),
        "creative-memory-withdrawal": ("Withdrawing a saved preference", "Check that a withdrawn preference is no longer applied."),
        "creative-memory-retrieval": ("Finding saved preferences", "Check how many relevant and unrelated examples a topic returns."),
        "creative-memory-permission": ("Requiring the owner's permission", "Check that a preference is saved only with its named owner's permission."),
    },
    "approval": {
        "action-approval-subject-binding": ("Approval stays with its subject", "Check that approval cannot authorize a different subject."),
        "action-approval-revoke-queued": ("Revoking queued approval", "Check that revoked approval stops queued work."),
        "action-approval-pause-restore": ("Restoring paused approvals", "Check that restoring approvals does not replay paused actions."),
        "action-approval-automatic-limits": ("Automatic approval limits", "Check that automatic approval respects its budget."),
        "action-approval-expiry": ("Approval expiry", "Check that refusing approval and delivery at expiry leaves the inbox and quota unchanged."),
    },
    "recovery": {
        "workflow-recovery-pending-restart": ("Recovering pending work", "Check how pending work resumes after restart."),
        "workflow-recovery-undelivered-retry": ("Retrying an undelivered handoff", "Check how an undelivered handoff is retried."),
        "workflow-recovery-committed-restart": ("Restarting after a committed step", "Check that a completed step is retained after restart."),
        "workflow-recovery-rework-restart": ("Restarting during rework", "Check that restart retains the rework state."),
        "workflow-recovery-crash-before-commit": ("Stopping before a delivery is saved", "Check that a retry leaves one effect."),
        "workflow-recovery-crash-after-commit": ("Stopping after a delivery is saved", "Check that repeating it adds no second effect."),
        "workflow-recovery-conflicting-delivery": ("Changed work under a used delivery ID", "Check that the receiver refuses it."),
        "workflow-recovery-unknown-delivery": ("Delivery the receiver cannot confirm", "Check that it stays unknown and is not repeated."),
    },
    "shadowing": {
        "shadowing-domain": ("Using the owner's example", "Check whether an owner example shapes the opening scenario."),
        "shadowing-ambiguity": ("Handling distinct uncertainties", "Check whether different uncertainties lead to different scenarios."),
        "shadowing-scope": ("Distinguishing roles and policies", "Check whether roles and policies ask for distinct decisions."),
        "shadowing-branching": ("Following different choices", "Check whether choices lead to distinct available follow-ups."),
    },
    "portability": {
        "portability-scene-delivery": (
            "Placing a game checkpoint", "Read back the approved checkpoint on a walkable tile in a synthetic room.",
        ),
        "portability-appointment-delivery": (
            "Reserving an appointment", "Read back the approved service and slot in a synthetic schedule.",
        ),
        "portability-scope": (
            "Keeping projects separate", "Refuse a different organization or project using the same job ID.",
        ),
        "portability-revocation": (
            "Stopping revoked work", "Block pending, revised and revoked requests before delivery.",
        ),
        "portability-recovery": (
            "Recovering interrupted delivery", "Resume the review and replay a lost acknowledgement without a second effect.",
        ),
        "portability-evidence": (
            "Checking independent evidence", "Keep missing or stale evidence pending and reject an incorrect result.",
        ),
    },
    "trial": {
        "trial-binding": (
            "Trial evidence binding", "Use synthetic inputs to check that a different revision or trial cannot reuse earlier evidence.",
        ),
        "trial-independence": (
            "Trial independence screening", "Use synthetic inputs to check that rehearsals and projects with the same owner are excluded.",
        ),
    },
}


def agent_title(agent_id: str) -> str | None:
    return _AGENT_TITLES.get(agent_id)


def parse_event_time(value: Any) -> datetime | None:
    """Accept valid timestamps with explicit time zones."""
    if not isinstance(value, str) or not _EVENT_TIME.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def display_metadata(
    source: str,
    row: dict[str, Any],
    *,
    org_id: str,
    native_id: str | None = None,
) -> dict[str, str]:
    """Build additive metadata without copying arbitrary task or worker text."""
    if source not in _SOURCE_DESCRIPTIONS:
        source = "unknown"
    title, purpose = _SOURCE_DESCRIPTIONS[source]
    agent_id = row.get("agent_id")
    known_agent = agent_title(agent_id) if isinstance(agent_id, str) else None
    if source == "role_check" and known_agent is not None:
        title = f"{known_agent} check"
    task_id = row.get("task_id")
    if isinstance(task_id, str):
        if source == "review-replay" and task_id in ("Review checker control", "Saved review replay"):
            title = task_id
        if source == "verification" and task_id in _VERIFICATION_PURPOSES:
            title, purpose = task_id, _VERIFICATION_PURPOSES[task_id]
        elif task_id in _CONTROL_DESCRIPTIONS.get(source, {}):
            title, purpose = _CONTROL_DESCRIPTIONS[source][task_id]

    fields = {"source": source, "display_title": title, "purpose": purpose}
    passed = row.get("passed")
    if source == "live_run" and isinstance(passed, bool):
        fields["observed_text"] = (
            "The run passed its recorded checks." if passed else "The run failed its recorded checks."
        )
    elif source in {"role_check", "verification", "startup", "playtest", "studio", "recovery", "memory", "approval", "shadowing", "portability", "trial"}:
        fields["expected_text"] = "The check should meet its stated criteria."
        if isinstance(passed, bool):
            fields["observed_text"] = "The check passed." if passed else "The check failed."

    timestamp = row.get("timestamp")
    if parse_event_time(timestamp) is not None:
        fields["occurred_at"] = timestamp

    pattern = _PUBLIC_IDS.get(source)
    if (
        pattern is not None
        and isinstance(native_id, str)
        and len(native_id) <= 192
        and pattern.fullmatch(native_id)
        and redact_text(native_id) == native_id
    ):
        try:
            scope = validate_slug(org_id)
        except ValueError:
            return fields
        fields["record_ref"] = f"eval:{scope}:{source}:{native_id}"
    return fields


def finalize_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy records and remove links for every occurrence of a duplicate reference."""
    refs = Counter(row["record_ref"] for row in rows if row.get("record_ref"))
    finalized = []
    for row in rows:
        item = dict(row)
        item.pop("_trace_candidate", None)
        if not item.get("record_ref") or refs[item["record_ref"]] > 1:
            item.pop("record_ref", None)
            item.pop("trace_ref", None)
        finalized.append(item)
    return finalized
