from datetime import datetime, timedelta, timezone
from hashlib import sha256
from os import link

import pytest

from pipeline import workflow_inputs
from pipeline.workflow_inputs import check_expiry, read_inputs, validate_grants


BINDING = {"run_id": "run", "step_id": "step", "agent_id": "agent", "role_id": "role", "revision": 1, "attempt": 1}
ASSIGNMENT = {**BINDING, "provider": {"transport_kind": "mock"}, "allowed_actions": ["read"]}


def grant(content=b"fixture", **fields):
    return {
        **BINDING,
        "path": "src/input.txt",
        "sha256": sha256(content).hexdigest(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
        **fields,
    }


def stage(root, content=b"fixture", **fields):
    record = grant(content, **fields)
    (root / record["sha256"]).write_bytes(content)
    return record


def test_reads_only_the_exact_grant_and_uses_the_snapshot_name(tmp_path):
    content = "staged text\né".encode()
    approved = stage(tmp_path, content)
    (tmp_path / "src").mkdir()
    (tmp_path / approved["path"]).write_text("decoy", encoding="utf-8")
    unrelated = grant(b"not staged", attempt=2)
    assert read_inputs(tmp_path, [approved, unrelated], ASSIGNMENT) == {approved["path"]: content.decode()}


@pytest.mark.parametrize("field", BINDING)
def test_other_assignment_has_no_inputs_even_without_a_snapshot_root(tmp_path, field):
    mismatch = 2 if field in {"revision", "attempt"} else "other"
    record = grant(**{field: mismatch})
    assert read_inputs(tmp_path / "missing", [record], ASSIGNMENT) == {}


@pytest.mark.parametrize("override", [{"provider": {"transport_kind": "app_server_stdio"}}, {"allowed_actions": []}])
def test_matching_grant_needs_mock_and_read_permission(tmp_path, override):
    record = stage(tmp_path)
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: assignment cannot receive staged inputs$"):
        read_inputs(tmp_path, [record], {**ASSIGNMENT, **override})


@pytest.mark.parametrize("raw", [None, {}, ["fixture"], [grant()] * 17])
def test_refuses_malformed_or_oversized_grant_lists(raw):
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: invalid grant"):
        validate_grants(raw)


@pytest.mark.parametrize("fields", [
    {"extra": "invalid"}, {"role_id": " "}, {"attempt": True}, {"revision": 0}, {"revision": "1"},
    {"expires_at": "2020-01-01T00:00:00"}, {"sha256": "a" * 63}, {"sha256": "A" * 64},
    {"sha256": "sha256:" + "a" * 64},
])
def test_refuses_invalid_grant_fields(fields):
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT:"):
        validate_grants([grant(**fields)])


@pytest.mark.parametrize("path", [
    "../secret.txt", "src\\input.txt", "src//input.txt", "C:/input.txt", "src/aux", "src/input.txt.",
    "src/.GIT/config", "src/.env.local", "src/data/input.txt", "logs/input.txt", "src/Credentials.json",
    "traces/input.txt", "packages/pipeline/src/pipeline/workflow_controller.py", "src/e\u0301.txt",
])
def test_refuses_nonportable_or_protected_logical_paths(path):
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: (invalid|prohibited) logical path$"):
        validate_grants([grant(path=path)])


def test_refuses_case_aliases_for_the_same_assignment():
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: duplicate logical path for assignment$"):
        validate_grants([grant(path="src/Input.txt"), grant()])


def test_allows_expired_grants_to_be_loaded_but_refuses_delivery(tmp_path):
    record = stage(tmp_path, expires_at="2020-01-01T00:00:00Z")
    assert validate_grants([record]) == [record]
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: grant expired$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)


def test_rechecks_expiry_after_snapshot_io(tmp_path, monkeypatch):
    expiry = datetime(2030, 1, 1, tzinfo=timezone.utc)
    record = stage(tmp_path, expires_at=expiry.isoformat())
    times = iter([expiry - timedelta(seconds=1), expiry, expiry])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(times).astimezone(tz)

    monkeypatch.setattr(workflow_inputs, "datetime", Clock)
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: grant expired$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: grant expired$"):
        check_expiry([record], ASSIGNMENT)


def test_refuses_missing_tampered_and_non_utf8_content_without_disclosure(tmp_path):
    record = grant(path="src/private-fixture.txt")
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input could not be opened safely$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)
    (tmp_path / record["sha256"]).write_bytes(b"different fixture")
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input failed integrity validation$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)
    invalid_utf8 = stage(tmp_path, b"\xff")
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input must be UTF-8$"):
        read_inputs(tmp_path, [invalid_utf8], ASSIGNMENT)


def test_bounds_total_payload_bytes(tmp_path):
    first = stage(tmp_path, b"1" * (16 * 1024))
    second = stage(tmp_path, b"2" * (16 * 1024), path="src/second.txt")
    empty = stage(tmp_path, b"", path="src/empty.txt")
    payloads = read_inputs(tmp_path, [first, second, empty], ASSIGNMENT)
    assert sum(len(text.encode()) for text in payloads.values()) == 32 * 1024
    extra = stage(tmp_path, b"3", path="src/extra.txt")
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged inputs exceed the size limit$"):
        read_inputs(tmp_path, [first, second, extra], ASSIGNMENT)


def test_refuses_hard_links_and_directories(tmp_path):
    record = grant()
    source = tmp_path / "fixture"
    source.write_bytes(b"fixture")
    target = tmp_path / record["sha256"]
    link(source, target)
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input could not be opened safely$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)
    target.unlink()
    target.mkdir()
    with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input could not be opened safely$"):
        read_inputs(tmp_path, [record], ASSIGNMENT)


def test_refuses_linked_files_and_root_ancestors(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    record = stage(source)
    linked_root = tmp_path / "redirect"
    linked_file = tmp_path / record["sha256"]
    try:
        linked_root.symlink_to(source, target_is_directory=True)
        linked_file.symlink_to(source / record["sha256"])
    except OSError as exc:
        pytest.skip(f"Platform does not permit symlinks: {exc}")
    for root in (tmp_path, linked_root, linked_root / "child"):
        with pytest.raises(ValueError, match=r"^REFUSE_INPUT: staged input could not be opened safely$"):
            read_inputs(root, [record], ASSIGNMENT)
