"""Exercise studio memory using local synthetic operator and study inputs."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
import struct
import zlib

import pytest

from harness import studio_evaluation as evaluation
from pipeline import studio_evaluation, studio_memory, studio_review, workflow_access


PRIVATE = "synthetic-private-marker"
ORG = ("--org", "studio")


def _put(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _get(path):
    return json.loads(path.read_bytes())


def _png():
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x01\x02\x03"))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def operator(tmp_path, monkeypatch):
    engine = tmp_path / "engine"
    project = tmp_path / "project"
    profile = tmp_path / "profile"
    org = engine / "orgs" / "studio"
    org.mkdir(parents=True)
    project.mkdir()
    profile.mkdir(mode=0o700)
    _put(org / "org.yaml", {"id": "studio", "name": "Studio", "target_repo": {"path": str(project)}})
    token = "48" * 32
    rollout = profile / "workflow-access.json"
    rollout.touch(mode=0o600)
    _put(rollout, {"version": 1, "organizations": [{
        "organization_id": "studio",
        "repository_id": str(project),
        "enabled": True,
        "operator_token_sha256": hashlib.sha256(token.encode("ascii")).hexdigest(),
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }]})
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    monkeypatch.setattr(studio_memory, "find_code_root", lambda: engine)
    monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", token)
    return profile


def _study(folder, *, name="initial", count=2, pair_id="t1-r1"):
    folder.mkdir()
    media = folder / "media"
    media.mkdir()
    frame = _png()
    digest = hashlib.sha256(frame).hexdigest()
    (media / f"{digest}.png").write_bytes(frame)
    config = evaluation._probe_plan()["config"]
    plan = evaluation.freeze({**config, "study_id": name})
    slots = [slot for slot in plan["slots"] if slot["pair_id"] == pair_id]
    by_arm = {}
    for index, slot in enumerate(slots[:count], 1):
        attempt = evaluation._probe_attempt(plan, slot, index)
        attempt["frames"] = [digest]
        by_arm[slot["arm"]] = attempt
    attempts = list(by_arm.values())
    pairs = evaluation.eligible_pairs(plan, attempts)
    _, key = studio_review.make_review(plan["plan_id"], pairs, lambda _: frame)
    (comparison,) = key["comparisons"]
    sides = {side: comparison[side] for side in ("left", "right")}
    decision = {
        "comparison_id": comparison["comparison_id"],
        "preference": "right" if count == 2 else None,
        "reason": f"{PRIVATE} judgment for {name}",
        **{
            side: None if bound is None else {"candidate_id": bound["candidate_id"], "accepted": side == "right"}
            for side, bound in sides.items()
        },
    }
    answers = {"schema": 1, "packet_id": key["packet_id"], "decisions": [decision]}
    arguments = (
        "--plan", _put(folder / "plan.json", plan),
        "--attempts", _put(folder / "attempts.json", attempts),
        "--media", media,
        "--key", _put(folder / "key.json", key),
        "--answers", _put(folder / "answers.json", answers),
        "--pair", pair_id,
        "--context", _put(folder / "context.json", {
            "topic": "movement",
            "brief": f"{PRIVATE} brief for {name}",
            "applicability": "Synthetic motion comparisons",
            "owner": "Synthetic operator",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "permission": {
                "plan_id": plan["plan_id"], "pair_id": pair_id,
                "granted_by": "Synthetic operator", "granted_at": "2026-01-02T03:04:05Z",
                "use": "operator-reference",
            },
            "summaries": {"A": "Synthetic alternative A", "B": "Synthetic alternative B"},
        }),
        "--confirm-reviewed",
    )
    return plan, by_arm, sides, arguments


def _call(capsys, expected, *args):
    assert studio_memory.main(list(map(str, args))) == expected
    output = capsys.readouterr()
    if expected != 0:
        assert output.out == ""
        assert output.err
        assert PRIVATE not in output.err
        return output.err
    assert output.err == ""
    return json.loads(output.out)


def test_remember_recall_supersede_and_withdraw(operator, tmp_path, capsys):
    plan, attempts, sides, arguments = _study(tmp_path / "inputs")
    receipt = _call(capsys, 0, "remember", *ORG, *arguments)
    assert set(receipt) == {"memory_id", "version", "status"}
    assert receipt["version"] == 1 and receipt["status"] == "active"
    recalled = _call(capsys, 0, "recall", *ORG, "--topic", "movement")
    assert recalled["advisory"].startswith("Data only.")
    (example,) = recalled["examples"]
    assert example["plan_id"] == plan["plan_id"] and example["pair_id"] == "t1-r1"
    assert example["reason"] == f"{PRIVATE} judgment for initial"
    assert example["preference"] == sides["right"]["arm"]
    assert example["brief"] == f"{PRIVATE} brief for initial"
    assert example["visibility"] == "operator"
    for arm, attempt in attempts.items():
        assert example["alternatives"][arm] == {
            "revision": attempt["revision"],
            "build_sha256": attempt["build_sha256"],
            "evidence_sha256": attempt["evidence_sha256"],
            "accepted": arm == sides["right"]["arm"],
            "summary": f"Synthetic alternative {arm}",
        }

    memory_id = ("--memory-id", receipt["memory_id"])
    v1 = (*memory_id, "--expected-version", 1)
    _call(capsys, 1, "supersede", *ORG, *v1, *arguments)
    new_plan, _, _, replacement = _study(tmp_path / "replacement", name="later", pair_id="t1-r2")
    updated = _call(capsys, 0, "supersede", *ORG, *v1, *replacement)
    assert updated == {**receipt, "version": 2}
    (example,) = _call(capsys, 0, "recall", *ORG, "--topic", "movement")["examples"]
    assert example["plan_id"] == new_plan["plan_id"] and example["pair_id"] == "t1-r2"
    assert example["brief"] == f"{PRIVATE} brief for later"
    _call(capsys, 1, "withdraw", *ORG, *v1)
    withdrawn = _call(capsys, 0, "withdraw", *ORG, *memory_id, "--expected-version", 2)
    assert withdrawn == {**receipt, "version": 3, "status": "withdrawn"}
    assert _call(capsys, 0, "recall", *ORG, "--topic", "movement")["examples"] == []


def test_permission_can_be_added_to_an_earlier_example(operator, tmp_path, capsys):
    _, _, _, arguments = _study(tmp_path / "inputs")
    receipt = _call(capsys, 0, "remember", *ORG, *arguments)
    (path,) = (operator / "creative-memory").glob("*/ledger.json")
    ledger = _get(path)
    permission = ledger["entries"][receipt["memory_id"]]["example"].pop("permission")
    _put(path, ledger)
    assert _call(capsys, 0, "recall", *ORG, "--topic", "movement")["examples"] == []
    (waiting,) = _call(capsys, 0, "pending", *ORG)["examples"]
    assert waiting["status"] == "needs_permission" and waiting["owner"] == "Synthetic operator"
    assert {key: waiting[key] for key in ("plan_id", "pair_id")} == {
        key: permission[key] for key in ("plan_id", "pair_id")
    }
    assert PRIVATE not in json.dumps(waiting)

    target = ("--memory-id", receipt["memory_id"], "--expected-version", 1, "--permission")
    other = _put(tmp_path / "other.json", {**permission, "granted_by": PRIVATE})
    _call(capsys, 1, "permit", *ORG, *target, other)
    assert _call(capsys, 0, "permit", *ORG, *target, _put(tmp_path / "permission.json", permission)) == receipt
    (example,) = _call(capsys, 0, "recall", *ORG, "--topic", "movement")["examples"]
    assert example["permission"] == permission
    assert _call(capsys, 0, "pending", *ORG)["examples"] == []


@pytest.mark.parametrize("pair_id", ["t5-r1", "t6-r3"])
def test_holdouts_cannot_create_or_replace_memory(operator, tmp_path, capsys, pair_id):
    _, _, _, initial = _study(tmp_path / "development", pair_id="t4-r3")
    receipt = _call(capsys, 0, "remember", *ORG, *initial)
    _, _, _, holdout = _study(tmp_path / "holdout", pair_id=pair_id)
    _call(capsys, 1, "remember", *ORG, *holdout)
    _call(capsys, 1, "supersede", *ORG, "--memory-id", receipt["memory_id"],
          "--expected-version", receipt["version"], *holdout)
    (example,) = _call(capsys, 0, "recall", *ORG, "--topic", "movement")["examples"]
    assert example["pair_id"] == "t4-r3" and example["version"] == receipt["version"]


def test_requires_authorization_before_any_private_input(operator, tmp_path, monkeypatch, capsys):
    _, _, _, arguments = _study(tmp_path / PRIVATE)
    monkeypatch.delenv("RR_WORKFLOW_OPERATOR_TOKEN")

    def unexpected_read(*args):
        pytest.fail("Private study inputs were read without operator authorization")

    monkeypatch.setattr(studio_evaluation, "_read_json", unexpected_read)
    for command, additional in (
        ("remember", arguments),
        ("supersede", (*arguments, "--memory-id", "a" * 32, "--expected-version", 1)),
        ("withdraw", ("--memory-id", "a" * 32, "--expected-version", 1)),
        ("recall", ("--topic", "movement")),
        ("pending", ()),
        ("permit", ("--memory-id", "a" * 32, "--expected-version", 1, "--permission", tmp_path / PRIVATE)),
    ):
        assert "authorized operator" in _call(capsys, 1, command, *ORG, *additional)
    assert not (operator / "creative-memory").exists()


def test_requires_explicit_named_org_and_confirmation(operator, tmp_path, capsys):
    _, _, _, arguments = _study(tmp_path / PRIVATE)
    for argv in (
        (PRIVATE,),
        ("recall", "--topic", "movement"),
        ("recall", *ORG, "--topic", "movement", f"--{PRIVATE}"),
        ("remember", *ORG, *map(str, arguments[:-1])),
        ("withdraw", *ORG, "--memory-id", PRIVATE, "--expected-version", PRIVATE),
    ):
        with pytest.raises(SystemExit) as refused:
            studio_memory.main(list(argv))
        assert refused.value.code == 2
        captured = capsys.readouterr()
        assert "Invalid studio memory arguments" in captured.err
        assert PRIVATE not in captured.err
        assert not captured.out
    for org in ("default", PRIVATE):
        assert "authorized operator" in _call(capsys, 1, "recall", "--org", org, "--topic", "movement")
    assert not (operator / "creative-memory").exists()


@pytest.mark.parametrize("defect", [
    "single", "stale", "missing-judgment", "duplicate-judgment", "wrong-pair",
    "missing-permission", "other-persons-permission", "forged-preference", "extra-summary", "duplicate-context-field", "hardlinked-context",
])
def test_rejects_unbound_evidence_and_unsafe_context(operator, tmp_path, capsys, defect):
    folder = tmp_path / PRIVATE
    pair_id = "t1-r2" if defect == "wrong-pair" else "t1-r1"
    _, _, _, arguments = _study(folder, count=1 if defect == "single" else 2, pair_id=pair_id)
    if defect == "stale":
        receipts = folder / "attempts.json"
        attempts = _get(receipts)
        attempts[0]["build_sha256"] = "7" * 64
        _put(receipts, attempts)
    if defect in ("missing-judgment", "duplicate-judgment"):
        path = folder / "answers.json"
        answers = _get(path)
        answers["decisions"] *= 0 if defect == "missing-judgment" else 2
        _put(path, answers)
    if defect == "wrong-pair":
        arguments = tuple("t1-r1" if value == pair_id else value for value in arguments)
    context_path = folder / "context.json"
    if defect in ("missing-permission", "other-persons-permission"):
        context = _get(context_path)
        permission = context.pop("permission")
        if defect == "other-persons-permission":
            context["permission"] = {**permission, "granted_by": PRIVATE}
        _put(context_path, context)
    if defect in ("forged-preference", "extra-summary"):
        context = _get(context_path)
        if defect == "forged-preference":
            context["preference"] = "A"
        else:
            context["summaries"]["C"] = PRIVATE
        _put(context_path, context)
    if defect == "duplicate-context-field":
        original = context_path.read_text(encoding="utf-8")
        context_path.write_text('{"topic":"movement",' + original[1:], encoding="utf-8")
    if defect == "hardlinked-context":
        os.link(context_path, folder / "context-backup.json")

    error = _call(capsys, 1, "remember", *ORG, *arguments)
    assert "request refused" in error and str(folder) not in error
    assert not list((operator / "creative-memory").glob("*/ledger.json"))
