"""Offline review-case grading with a fixed catalog of deterministic checkers."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
import inspect
import json
from pathlib import Path
import sys
from typing import Any

from .dashboard_records import parse_event_time
from .org_context import resolve_org
from .org_resolver import confined_path, find_code_root, select_org, validate_slug
from .review_cases import digest, store

_MAX_JSON = 64_000
_CASE_KEYS = {
    "id", "family", "mode", "split", "severity", "checker", "input", "controls", "clean_control",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _save_transition(fixture: dict, output: object) -> bool:
    expected = []
    writes = 0
    pending = False
    for event in fixture["events"]:
        if event == "complete":
            pending = False
        elif not pending:
            writes += 1
            pending = True
        expected.append(writes)
    return isinstance(output, list) and all(type(count) is int for count in output) and output == expected


def _save_policy(fixture: dict, output: object) -> bool:
    transitions = {"idle_click", "pending_click", "pending_complete", "idle_complete"}
    if not isinstance(output, dict) or output.keys() != transitions:
        return False
    if not all(action in ("write", "ignore", "finish") for action in output.values()):
        return False
    pending = False
    expected_pending = False
    for event in fixture["events"]:
        action = output[("pending" if pending else "idle") + "_" + event]
        expected = "ignore"
        if not expected_pending and event == "click":
            expected = "write"
            expected_pending = True
        elif expected_pending and event == "complete":
            expected = "finish"
            expected_pending = False
        if action != expected:
            return False
        if action != "ignore":
            pending = action == "write"
    return True


def _review_decision(fixture: dict, output: object) -> bool:
    if not fixture["required_satisfied"]:
        expected = {"decision": "return", "severity": "high"}
    elif not fixture["optional_present"]:
        expected = {"decision": "accept", "severity": "low"}
    else:
        expected = {"decision": "accept", "severity": "none"}
    return isinstance(output, dict) and output == expected


_CHECKERS = {
    "save-transition-v1": ("reduced", _save_transition),
    "save-policy-v1": ("runnable", _save_policy),
    "review-decision-v1": ("reduced", _review_decision),
}


def _validate_fixture(checker: str, fixture: object) -> None:
    if not isinstance(fixture, dict):
        raise ValueError("A review fixture must be a JSON object")
    if checker == "review-decision-v1":
        if fixture.keys() != {"required_satisfied", "optional_present"} or not all(
            type(value) is bool for value in fixture.values()
        ):
            raise ValueError("A review-decision fixture needs two boolean observations")
        return
    events = fixture.get("events")
    if fixture.keys() != {"events"} or not isinstance(events, list) or not 1 <= len(events) <= 100:
        raise ValueError("A Save fixture must contain 1–100 events")
    if not all(event in ("click", "complete") for event in events):
        raise ValueError("Unsupported Save event")
    if checker == "save-policy-v1":
        states = set()
        pending = False
        for event in events:
            states.add((pending, event))
            pending = event == "click"
        if len(states) != 4:
            raise ValueError("A Save policy fixture must exercise all four transitions")


def validate_case(case: Any, *, split: str) -> dict:
    if not isinstance(case, dict) or case.keys() != _CASE_KEYS:
        raise ValueError("Invalid review case fields")
    if split not in {"dev", "holdout"} or case["split"] != split:
        raise ValueError("Review case belongs to a different split")
    for field in ("id", "family"):
        value = validate_slug(case[field])
        if len(value) > 80 or value.startswith("holdout-") != (split == "holdout"):
            raise ValueError("Review case ID or family is outside its split namespace")
    if case["severity"] not in ("high", "medium", "low", "none") or type(case["clean_control"]) is not bool:
        raise ValueError("Invalid severity or clean-control flag")
    checker = case["checker"]
    if not isinstance(checker, str) or checker not in _CHECKERS or _CHECKERS[checker][0] != case["mode"]:
        raise ValueError("Unknown checker or case mode")
    case_input = case["input"]
    if not isinstance(case_input, dict) or case_input.keys() != {"brief", "fixture"}:
        raise ValueError("Review case input must contain only a brief and fixture")
    if not isinstance(case_input["brief"], str) or not 1 <= len(case_input["brief"].strip()) <= 8_000:
        raise ValueError("A bounded review brief is required")
    fixture = case_input["fixture"]
    _validate_fixture(checker, fixture)
    if case["clean_control"] and (checker != "review-decision-v1" or not fixture["required_satisfied"]):
        raise ValueError("A clean control must represent a review with all required criteria met")
    controls = case["controls"]
    if not isinstance(controls, dict) or controls.keys() != {"broken", "corrected"}:
        raise ValueError("Broken and corrected outputs are required to verify the checker")
    if len(json.dumps(case, ensure_ascii=False, allow_nan=False).encode("utf-8")) > _MAX_JSON:
        raise ValueError("Review case exceeds the input limit")
    return case


def worker_input(case: dict) -> dict:
    """Create the isolated worker envelope without any verifier input or answer."""
    validate_case(case, split=case["split"])
    return deepcopy(case["input"])


def grade_output(case: dict, output: object) -> bool:
    validate_case(case, split=case["split"])
    _, checker = _CHECKERS[case["checker"]]
    return checker(case["input"]["fixture"], output)


def controls_pass(case: dict) -> bool:
    return not grade_output(case, case["controls"]["broken"]) and grade_output(case, case["controls"]["corrected"])


@lru_cache
def _checker_revision(checker_id: str) -> str:
    return digest([inspect.getsource(_CHECKERS[checker_id][1]), inspect.getsource(_validate_fixture)])


def checker_fingerprint(case: dict) -> str:
    validate_case(case, split=case["split"])
    return digest([_checker_revision(case["checker"]), case])


def read_json(path: Path) -> Any:
    with path.open("rb") as handle:
        payload = handle.read(_MAX_JSON + 1)
    if len(payload) > _MAX_JSON:
        raise ValueError("Review JSON exceeds the input limit")
    return json.loads(payload)


def _shared_cases(split: str) -> list[dict]:
    path = confined_path(find_code_root(), f"evals/review_suite/{split}.json")
    records = read_json(path)
    if not isinstance(records, list):
        raise ValueError("Review suite must contain a list of cases")
    return [validate_case(case, split=split) for case in records]


def _unique(cases: list[dict]) -> list[dict]:
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate review case ID")
    return cases


def load_dev_cases(data_dir: Path, org_id: str) -> list[dict]:
    cases = load_shared_dev_cases()
    with store(data_dir, org_id) as db:
        if db is not None:
            cases.extend(
                validate_case(json.loads(raw), split="dev")
                for (raw,) in db.execute("SELECT case_json FROM approvals WHERE org = ? ORDER BY case_id", (org_id,))
            )
    return _unique(cases)


def load_shared_dev_cases() -> list[dict]:
    return _unique(_shared_cases("dev"))


def load_holdout_cases() -> list[dict]:
    """Read the separately reserved synthetic suite for the promotion controller."""
    return _unique(_shared_cases("holdout"))


def _dev_case(data_dir: Path, org_id: str, case_id: str) -> dict:
    for case in load_dev_cases(data_dir, org_id):
        if case["id"] == case_id:
            return case
    raise ValueError("Unknown development review case")


def replay(data_dir: Path, org_id: str, case_id: str, output: object) -> dict:
    """Grade one parsed output offline and persist a fingerprint-bound receipt."""
    case = _dev_case(data_dir, org_id, case_id)
    passed = controls_pass(case) and grade_output(case, output)
    fingerprint = checker_fingerprint(case)
    at = utc_now()
    with store(data_dir, org_id, write=True) as db:
        db.execute(
            """INSERT INTO results VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (org, case_id) DO UPDATE SET fingerprint = excluded.fingerprint,
                 passed = excluded.passed, recorded_at = excluded.recorded_at""",
            (org_id, case_id, fingerprint, int(passed), at),
        )
    return {"passed": passed, "checker_fingerprint": fingerprint, "recorded_at": at}


def eval_rows(data_dir: Path, org_id: str) -> list[dict]:
    """Return generic control and result rows without source case IDs or content."""
    with store(data_dir, org_id) as db:
        saved = {} if db is None else {
            case_id: (fingerprint, passed, timestamp)
            for case_id, fingerprint, passed, timestamp in db.execute(
                "SELECT case_id, fingerprint, passed, recorded_at FROM results WHERE org = ?", (org_id,),
            )
        }
    rows = []
    # Group only within this snapshot. Private identifiers must not be guessable.
    for index, case in enumerate(load_dev_cases(data_dir, org_id)):
        group = f"review-{index + 1}"
        rows.append({**_row("Review checker control", controls_pass(case)), "case_group": group})
        receipt = saved.get(case["id"])
        if receipt is not None:
            fingerprint, passed, timestamp = receipt
            if parse_event_time(timestamp) is not None and fingerprint == checker_fingerprint(case):
                rows.append({**_row("Saved review replay", passed == 1, timestamp), "case_group": group})
    return rows


def _row(task_id: str, passed: bool, timestamp: str | None = None) -> dict:
    return {
        "task_id": task_id,
        "agent_id": "review-replay",
        "passed": passed,
        "score": float(passed),
        "faults": [] if passed else ["review-behavior"],
        "timestamp": timestamp,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=find_code_root())
    parser.add_argument("--org")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("input", help="Emit only the approved worker brief and fixture")
    prepare.add_argument("case_id")
    run = commands.add_parser("grade", help="Grade and record a development output file as JSON data")
    run.add_argument("case_id")
    run.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        org = resolve_org(args.repo, select_org(args.org))
        if args.command == "input":
            report = worker_input(_dev_case(org.data_dir, org.org_id, args.case_id))
        else:
            report = replay(org.data_dir, org.org_id, args.case_id, read_json(args.output))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report.get("passed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
