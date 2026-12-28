"""Managed collaboration uses engine grants and treats conversation as data."""

from collections.abc import Mapping

from .redaction import redact_text
from .workflow_engine import send_message
from .workflow_spec import WorkflowContractError
from .workflow_store import Record, WorkflowStore


def deliver_message(
    store: WorkflowStore,
    *,
    assignment: Record,
    recipient_step_id: str,
    message: Mapping[str, object],
) -> Record:
    if not isinstance(message, Mapping) or not isinstance(message.get("body"), str):
        raise WorkflowContractError("REFUSE_CHANNEL: message body must be text")
    raw = dict(message)
    for field, trusted in (
        ("sender_assignment_id", assignment["assignment_id"]),
        ("recipient_step_id", recipient_step_id),
        ("revision", assignment["revision"]),
    ):
        if field in raw and raw[field] != trusted:
            raise WorkflowContractError(f"REFUSE_CHANNEL: mismatched {field}")
        raw[field] = trusted
    raw["body"] = redact_text(message["body"])
    return send_message(
        store, sender_assignment_id=assignment["assignment_id"],
        recipient_step_id=recipient_step_id, message=raw,
    )
