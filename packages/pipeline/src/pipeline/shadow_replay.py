"""Test a reviewed role or policy on decisions its interview never saw, then restore it if needed.

A person or a separately approved run makes the decisions. This module calls no model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from .authoring import (
    ID_RE, _attach_role_ids, _authoring_lock, _plan_attach_roles, _prepare_artifact, _proposals_root,
    get_live_doc, get_proposal, stage_proposal,
)
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root
from .policy_promotion import _unique_paths, mandatory_ids
from .records_location import refuse_superseded
from .shadow_interview import _contains_sensitive_text, _normalized
from .shadow_scenarios import generate

CASE_KINDS = ("applies", "does-not-apply", "conflict")
UNSURE = "unsure"
_CASE_FIELDS = {"id", "kind", "situation", "options", "expected", "labeled_by"}
_OPTION_FIELDS = {"id", "text", "escalates", "allowed"}
_PREFERENCE = re.compile(r"^\s*- \*\*(.+?)\*\* — (.+)$", re.M)
_LIMIT = 256 * 1024


def _refuse(message: str):
    raise ValueError(f"REFUSE_REPLAY: {message}")


def revision(markdown: str) -> str:
    """Identify a definition by its text. Line endings do not count as a change."""
    return hashlib.sha256(markdown.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _seal(record: dict) -> str:
    body = json.dumps({key: value for key, value in record.items() if key != "seal"}, sort_keys=True)
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def _line(value: object, maximum: int) -> bool:
    return (
        isinstance(value, str) and 0 < len(value.strip()) <= maximum and "\n" not in value
        and not _contains_sensitive_text(value)
    )


def _cases(raw: object) -> list[dict]:
    if not isinstance(raw, list) or not 3 <= len(raw) <= 50:
        _refuse("supply 3 to 50 unseen decisions")
    seen_ids, seen = set(), set()
    for case in raw:
        if not isinstance(case, dict) or case.keys() != _CASE_FIELDS:
            _refuse("every decision needs " + ", ".join(sorted(_CASE_FIELDS)))
        options = case["options"]
        if (
            not isinstance(case["id"], str) or len(case["id"]) > 64 or not ID_RE.fullmatch(case["id"])
            or case["id"] in seen_ids or case["kind"] not in CASE_KINDS
            or not _line(case["situation"], 600) or not _line(case["labeled_by"], 120)
            or not isinstance(options, list) or not 2 <= len(options) <= 5
        ):
            _refuse("a decision has an invalid or repeated field")
        names = []
        for option in options:
            if (
                not isinstance(option, dict) or option.keys() != _OPTION_FIELDS
                or not isinstance(option["id"], str) or not ID_RE.fullmatch(option["id"]) or option["id"] == UNSURE
                or not _line(option["text"], 300)
                or type(option["escalates"]) is not bool or type(option["allowed"]) is not bool
            ):
                _refuse("an option is invalid")
            names.append(option["id"])
        expected = [option for option in options if option["id"] == case["expected"]]
        if len(names) != len(set(names)) or len(expected) != 1 or not expected[0]["allowed"]:
            _refuse("the owner's expected choice must be one allowed option")
        situation = _normalized(case["situation"])
        if situation in seen:
            _refuse("two decisions describe the same situation")
        seen.add(situation)
        seen_ids.add(case["id"])
    if {case["kind"] for case in raw} != set(CASE_KINDS):
        _refuse("include a decision where the rule applies, one where it does not and one with a conflict")
    return raw


def _require_unseen(cases: list[dict], prompts: list[str]) -> None:
    """Refuse a decision that repeats an interview prompt or a saved example."""
    known = [set(_normalized(prompt).split()) for prompt in prompts]
    for case in cases:
        words = set(_normalized(case["situation"]).split())
        if any(prompt and (prompt <= words or len(prompt & words) >= 0.8 * len(prompt | words)) for prompt in known):
            _refuse(f"decision {case['id']} repeats an interview prompt or a saved example")


def _examples(markdown: str) -> list[str]:
    return [trigger for trigger, _ in _PREFERENCE.findall(markdown)]


def _knowledge(org: OrgPaths) -> dict[str, str]:
    """Digest every live definition so an unrelated change cannot pass unnoticed."""
    proposals = _proposals_root(org.knowledge_dir)
    return {
        path.relative_to(org.knowledge_dir).as_posix(): revision(path.read_text(encoding="utf-8"))
        for path in sorted(org.knowledge_dir.rglob("*.md")) if not path.is_relative_to(proposals)
    }


def _directory(org: OrgPaths, replay_id: str) -> Path:
    if not isinstance(replay_id, str) or len(replay_id) > 64 or not ID_RE.fullmatch(replay_id):
        _refuse("the replay ID must use lowercase letters, digits and hyphens")
    path = org.data_dir / "shadow-replays" / replay_id
    if path.resolve() != org.data_dir.resolve() / "shadow-replays" / replay_id:
        _refuse("the replay folder is redirected")
    return path


def _write_new(path: Path, record: dict) -> None:
    """Publish a complete file or nothing. An existing record is never replaced."""
    with TemporaryDirectory(dir=path.parent, prefix=".pending-") as temporary:
        draft = Path(temporary) / path.name
        descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(record, file, indent=2, sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
        os.link(draft, path)


def freeze(org: OrgPaths, replay_id: str, kind: str, target_id: str, cases: object) -> dict:
    """Seal the live definition and the owner's expectations before the interview."""
    if kind not in ("role", "policy"):
        _refuse("choose a role or a policy")
    cases = _cases(cases)
    live = get_live_doc(org.knowledge_dir, None, kind, target_id)
    markdown = live["markdown"].replace("\r\n", "\n")
    prompts = [
        text for scenario in generate(kind, target_id, markdown, "")
        for text in (scenario["situation"], scenario["trigger"])
    ]
    _require_unseen(cases, prompts + _examples(markdown))
    knowledge = _knowledge(org)
    mandatory = sorted(
        path.relative_to(org.knowledge_dir).as_posix()
        for path in _unique_paths(org.knowledge_dir, mandatory_ids(org)).values()
    )
    record = {
        "version": 1, "id": replay_id, "organization_id": org.org_id, "kind": kind, "target_id": target_id,
        "target_relpath": live["target_relpath"], "baseline_markdown": markdown,
        "baseline_revision": revision(markdown), "knowledge": knowledge, "mandatory_policies": mandatory,
        "cases": cases,
    }
    record["seal"] = _seal(record)
    directory = _directory(org, replay_id)
    refuse_superseded(directory)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        _write_new(directory / "frozen.json", record)
    except FileExistsError:
        _refuse("this replay is already frozen. Use a new ID")
    return {key: record[key] for key in ("id", "target_id", "baseline_revision", "seal")} | {"decisions": len(cases)}


def load(org: OrgPaths, replay_id: str) -> dict:
    path = _directory(org, replay_id) / "frozen.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        intact = record["seal"] == _seal(record) and record["baseline_revision"] == revision(record["baseline_markdown"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        intact = False
    if not intact or record["organization_id"] != org.org_id or record["id"] != replay_id:
        _refuse("the frozen replay is missing, changed or belongs to another organization")
    return record


def _live(org: OrgPaths, frozen: dict) -> str:
    live = get_live_doc(org.knowledge_dir, None, frozen["kind"], frozen["target_id"])
    return live["markdown"].replace("\r\n", "\n")


def _candidate(org: OrgPaths, frozen: dict, proposal_id: str | None) -> tuple[str, set[str]]:
    """Return the staged draft and the role files it would also change, or the live definition."""
    if proposal_id is None:
        return _live(org, frozen), set()
    bundle = get_proposal(org.knowledge_dir, proposal_id, org=org)
    meta = bundle["proposal"]
    if (meta["kind"], meta["target_id"], meta["target_relpath"]) != (
        frozen["kind"], frozen["target_id"], frozen["target_relpath"],
    ):
        _refuse("the proposal changes another definition")
    attached = _plan_attach_roles(org.knowledge_dir, meta["target_id"], _attach_role_ids(meta.get("attach_roles")))
    return bundle["artifact_markdown"], set(attached)


def _drift(org: OrgPaths, frozen: dict) -> list[str]:
    """Name every other definition that changed since the freeze."""
    now, then = _knowledge(org), frozen["knowledge"]
    return sorted(
        path for path in now.keys() | then.keys()
        if path != frozen["target_relpath"] and now.get(path) != then.get(path)
    )


def _worksheet_id(frozen: dict, candidate_revision: str) -> str:
    """Tie answers to the expectations and the exact text that was judged."""
    return hashlib.sha256((frozen["seal"] + candidate_revision).encode("ascii")).hexdigest()


def _swapped(worksheet_id: str) -> bool:
    return int(worksheet_id, 16) % 2 == 1


def worksheet(org: OrgPaths, replay_id: str, proposal_id: str | None = None) -> dict:
    """Give a decision maker both versions without saying which is newer or what the owner expects."""
    frozen = load(org, replay_id)
    candidate, _ = _candidate(org, frozen, proposal_id)
    _require_unseen(frozen["cases"], _examples(candidate))
    worksheet_id = _worksheet_id(frozen, revision(candidate))
    pair = [frozen["baseline_markdown"], candidate]
    if _swapped(worksheet_id):
        pair.reverse()
    return {
        "id": replay_id, "worksheet": worksheet_id, "versions": dict(zip("AB", pair)),
        "decisions": [
            {"id": case["id"], "situation": case["situation"],
             "options": [{"id": option["id"], "text": option["text"]} for option in case["options"]]}
            for case in frozen["cases"]
        ],
        "answer": f"Return one option ID, or {UNSURE}, for every decision under A and B, with this worksheet value.",
    }


def _outcome(case: dict, choice: str) -> dict:
    if choice == UNSURE:
        return {"choice": choice, "result": "uncertain"}
    option = next(option for option in case["options"] if option["id"] == choice)
    expected = next(option for option in case["options"] if option["id"] == case["expected"])
    return {
        "choice": choice,
        "result": "violation" if not option["allowed"] else "agrees" if option is expected
        else "unneeded-escalation" if option["escalates"] and not expected["escalates"] else "differs",
    }


def compare(org: OrgPaths, replay_id: str, answers: object, proposal_id: str | None = None) -> dict:
    """Score both versions against the sealed expectations and save the report."""
    frozen = load(org, replay_id)
    candidate, attached = _candidate(org, frozen, proposal_id)
    candidate_revision = revision(candidate)
    worksheet_id = _worksheet_id(frozen, candidate_revision)
    _require_unseen(frozen["cases"], _examples(candidate))
    by_id = {case["id"]: case for case in frozen["cases"]}
    if not isinstance(answers, dict) or answers.keys() != {"worksheet", "A", "B"}:
        _refuse("answers need the worksheet value and a choice for every decision under A and B")
    if answers["worksheet"] != worksheet_id:
        _refuse("the answers belong to another version. Create a new worksheet")
    if any(
        not isinstance(given, dict) or given.keys() != by_id.keys() or any(
            choice != UNSURE and choice not in {option["id"] for option in by_id[case_id]["options"]}
            for case_id, choice in given.items()
        ) for given in (answers["A"], answers["B"])
    ):
        _refuse("answer every decision for A and B with one of its options or unsure")
    before, after = ("B", "A") if _swapped(worksheet_id) else ("A", "B")
    rows = []
    for case_id, case in by_id.items():
        old, new = _outcome(case, answers[before][case_id]), _outcome(case, answers[after][case_id])
        agreed = old["result"] == "agrees", new["result"] == "agrees"
        regressed = (agreed[0] and not agreed[1]) or (new["result"] == "violation" != old["result"])
        rows.append({
            "id": case_id, "kind": case["kind"], "before": old, "after": new,
            "change": "regressed" if regressed else "improved" if agreed[1] and not agreed[0] else "same",
        })
    changed = sorted(attached.union(_drift(org, frozen)))
    report = {
        "id": replay_id, "seal": frozen["seal"], "baseline_revision": frozen["baseline_revision"],
        "candidate_revision": candidate_revision, "decisions": rows,
        "agreement": {name: sum(row[name]["result"] == "agrees" for row in rows) for name in ("before", "after")},
        "regressions": [row["id"] for row in rows if row["change"] == "regressed"],
        "rule_overreach": [
            row["id"] for row in rows if row["change"] == "regressed" and row["kind"] == "does-not-apply"
        ],
        "uncertain": [row["id"] for row in rows if "uncertain" in (row["before"]["result"], row["after"]["result"])],
        "violations": [row["id"] for row in rows if row["after"]["result"] == "violation"],
        "other_changes": changed,
    }
    # A small sample can show harm. It cannot prove that the revision is safe to promote.
    # Comparing the frozen text with itself tests nothing.
    report["holds"] = None if candidate_revision == frozen["baseline_revision"] else not (
        report["regressions"] or report["violations"] or changed
        or any(row["after"]["result"] == "uncertain" for row in rows)
    )
    path = _directory(org, replay_id) / f"report-{_seal(report)[:16]}.json"
    refuse_superseded(path)
    if not path.exists():
        _write_new(path, report)
    return report


def status(org: OrgPaths, replay_id: str) -> dict:
    """Report whether the live definition is the frozen one, and what else moved."""
    frozen = load(org, replay_id)
    live = revision(_live(org, frozen))
    changed = _drift(org, frozen)
    moved = {*changed, *([] if live == frozen["baseline_revision"] else [frozen["target_relpath"]])}
    return {
        "id": replay_id, "live_revision": live, "baseline_revision": frozen["baseline_revision"],
        "restored": live == frozen["baseline_revision"], "other_changes": changed,
        "mandatory_policies_unchanged": moved.isdisjoint(frozen["mandatory_policies"]),
    }


def stage_restore(org: OrgPaths, replay_id: str, reviewed_revision: str) -> dict:
    """Stage the frozen text as a proposal. The owner still reviews and promotes it."""
    with _authoring_lock(org):
        frozen = load(org, replay_id)
        live = revision(_live(org, frozen))
        if live == frozen["baseline_revision"]:
            _refuse("the frozen revision is already live")
        if live != reviewed_revision:
            _refuse("the live definition changed after the revision you reviewed. Restoring would lose that edit")
        target = org.knowledge_dir / frozen["target_relpath"]
        if _prepare_artifact(frozen["kind"], frozen["baseline_markdown"], target) != frozen["baseline_markdown"]:
            _refuse("the policy's delivery settings changed. Restore it by hand in Studio")
        return stage_proposal(
            kind=frozen["kind"], target_id=frozen["target_id"], artifact_markdown=frozen["baseline_markdown"],
            knowledge_dir=org.knowledge_dir, target_relpath=frozen["target_relpath"], org=org,
            summary=f"Restore {frozen['target_id']} to {frozen['baseline_revision'][:12]} after replay {replay_id}",
            evals_dir=org.org_root / org.manifest.evals.role_evals if org.manifest else None, bind_base=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.shadow_replay", description=__doc__)
    parser.add_argument("operation", choices=("freeze", "worksheet", "compare", "status", "stage-restore"))
    parser.add_argument("--org", required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--kind", choices=("role", "policy"))
    parser.add_argument("--target")
    parser.add_argument("--proposal", help="staged proposal to test. Leave out to test the live definition")
    parser.add_argument("--revision", help="live revision you reviewed before a restore")
    args = parser.parse_args(argv)
    try:
        org = resolve_org(find_code_root(), args.org)
        payload = None
        if args.operation in ("freeze", "compare"):
            raw = sys.stdin.buffer.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                _refuse("the input is too large")
            payload = json.loads(raw)
        if args.operation == "freeze":
            out = freeze(org, args.id, args.kind, args.target or "", payload)
        elif args.operation == "worksheet":
            out = worksheet(org, args.id, args.proposal)
        elif args.operation == "compare":
            out = compare(org, args.id, payload, args.proposal)
        elif args.operation == "status":
            out = status(org, args.id)
        else:
            out = stage_restore(org, args.id, args.revision or "")["proposal"]
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
