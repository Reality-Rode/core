"""Replay synthetic role feedback calls against disposable organization state."""

from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from . import authoring, session_hook, usage
from .injector import _parse_frontmatter

_ORG = "feedback-control"
_ROLES = {
    "role-coordinator": "Coordinator",
    "role-reviewer": "Reviewer",
    "role-security-reviewer": "Security Reviewer",
    "role-tester": "Tester",
}


def _fixture(root: Path) -> Path:
    org = root / "orgs" / _ORG
    knowledge = org / "knowledge"
    (knowledge / "roles").mkdir(parents=True)
    (knowledge / "workflows").mkdir()
    (org / "org.yaml").write_text(json.dumps({
        "id": _ORG, "name": "Synthetic role feedback",
        "default_workflow": "feedback-control", "active_roles": list(_ROLES),
        "completion": {"changelist": False},
    }), encoding="utf-8")
    for role_id, name in _ROLES.items():
        (knowledge / "roles" / f"{role_id}.md").write_text(
            f"---\nid: {role_id}\ntype: role\nname: {name}\neffective_from: 2026-01-01\n"
            f"source: synthetic\nowner: control\nconfidence: 1.0\n"
            f"---\n# {name}\n\nFollow the assigned synthetic workflow step.\n",
            encoding="utf-8",
        )
    steps = "".join(f"  - {role_id}\n" for role_id in _ROLES)
    (knowledge / "workflows" / "feedback-control.md").write_text(
        "---\nid: feedback-control\ntype: workflow\neffective_from: 2026-01-01\nsteps:\n"
        + steps + "source: synthetic\nowner: control\nconfidence: 1.0\n---\n# Synthetic workflow\n",
        encoding="utf-8",
    )
    return org


def _cli(command: str, session: str, *args: str, payload: dict | None = None) -> tuple[int, dict]:
    stdout = StringIO()
    with patch("sys.stdin", StringIO(json.dumps(payload))), redirect_stdout(stdout):
        exit_code = session_hook.main([command, "--session", session, "--org", _ORG, *args])
    return exit_code, json.loads(stdout.getvalue())


def _check_case(root: Path, case: dict) -> list[str]:
    org = _fixture(root)
    session = case["id"]
    state_file = org / "data" / "role-sessions" / f"{session}.json"
    runs_file = org / "data" / "role-runs.jsonl"
    with (
        patch.object(session_hook, "find_core_root", return_value=root),
        patch.object(session_hook, "_directory_route", return_value=None),
        patch.object(session_hook.git_enforcement, "snapshot", return_value=None),
        patch.object(usage, "current", return_value=None),
    ):
        code, admission = _cli("admit", session, "--task", "Coordinate a synthetic trial")
        if code or admission.get("role_id") != "role-coordinator" or "Reusable role feedback" not in admission["pack_text"]:
            return ["Synthetic session did not receive the feedback instructions."]
        if _cli("record", session, "--actions", "read_file", "--no-git-check")[0]:
            return ["Synthetic session could not record its initial turn."]
        state_before, runs_before = state_file.read_bytes(), runs_file.read_bytes()
        receipts = [
            _cli("feedback", session, "--request-json", "-", payload={
                **request, "request_id": f'{session}-{0 if case.get("retry") else index}',
            })
            for index, request in enumerate(case["replay"])
        ]
        state_unchanged = state_file.read_bytes() == state_before and runs_file.read_bytes() == runs_before
        code, _ = _cli("record", session, "--actions", "read_file", "--no-git-check")

    expected = case["expected"]
    proposals = {path.name for path in (org / "knowledge" / "proposals").glob("feedback-*") if path.is_dir()}
    saved = {receipt.get("id") for status, receipt in receipts if status == 0}
    faults = []
    if len(receipts) != expected["calls"]:
        faults.append("Replay made an unexpected number of feedback calls.")
    if len(proposals) != expected["proposals"] or proposals != saved:
        faults.append("Stored proposals and successful receipts did not match the expected count.")
    for index, (status, receipt) in enumerate(receipts):
        url = urlsplit(receipt.get("review_url") or "")
        if (
            status or receipt.get("ok") is not True or receipt.get("status") != "staged"
            or receipt.get("role_id") != expected["target"]
            or (url.scheme, url.netloc) != ("http", "127.0.0.1:5173")
            or url.path != f"/o/{_ORG}/studio"
            or parse_qs(url.query).get("proposal") != [receipt.get("id")]
            or bool(receipt.get("duplicate")) != bool(case.get("retry") and index)
        ):
            faults.append("The receipt did not identify the expected pending proposal and target.")
            break
    if "metadata" in expected and len(saved) == 1:
        detail = authoring.get_proposal(org / "knowledge", next(iter(saved)))
        fields = _parse_frontmatter(detail["artifact_markdown"])
        if any(fields.get(key) != value for key, value in expected["metadata"].items()):
            faults.append("The staged policy did not retain the suggested metadata.")
    if not state_unchanged or code:
        faults.append("Capture changed the session or run log, or prevented further recording.")
    return faults


def controls(repo_root: Path) -> list[dict]:
    """Return actual offline replay results, with synthetic labels only."""
    case_file = repo_root / "evals" / "role_feedback" / "cases.json"
    try:
        cases = json.loads(case_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [_row("fixtures", ["The role feedback fixture could not be read."])]
    rows = []
    for case in cases:
        try:
            with TemporaryDirectory(prefix="rr-feedback-control-") as directory:
                faults = _check_case(Path(directory), case)
        except Exception:
            faults = ["The offline role feedback replay could not complete."]
        rows.append(_row(case["id"], faults))
    return rows


def _row(case_id: str, faults: list[str]) -> dict:
    return {
        "task_id": f"role-feedback-{case_id}", "agent_id": "role-feedback-replay",
        "passed": not faults, "score": float(not faults), "faults": faults, "timestamp": None,
    }
