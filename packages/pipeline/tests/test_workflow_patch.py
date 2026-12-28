import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from pipeline import workflow_patch
from pipeline.workflow_patch import apply_managed_patch, capture_patch_baseline, verify_patch_application
from pipeline.workflow_spec import WorkflowContractError


def _git(repo, *args, input=None):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    return subprocess.run(
        ["git", "-c", f"core.hooksPath={os.devnull}", *args], cwd=repo, env=env,
        input=input, capture_output=True, check=True, text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    _git(repo, "init", "--template=")
    (repo / "src").mkdir()
    (repo / "src" / "change.txt").write_bytes(b"old\n")
    (repo / "src" / "remove.txt").write_bytes(b"remove\n")
    (repo / "outside.txt").write_bytes(b"outside\n")
    (repo / ".gitignore").write_bytes(b"*.ignored\n")
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "Fixture")
    return repo


@pytest.fixture
def request_fields(repo, tmp_path):
    storage = tmp_path / "broker"
    head = capture_patch_baseline(repo, storage_root=storage)
    return {
        "storage_root": storage,
        "baseline_head": head,
        "assignment": {
            "assignment_id": "assignment-1", "output_contract": "patch-v1",
            "allowed_actions": ["propose_patch"], "exclusive_paths": ["src/"],
        },
        "permissions": {
            "allowed_actions": ["propose_patch"], "exclusive_paths": ["src/"], "denied_paths": [],
        },
    }


def _payload(fields, operations, **overrides):
    return json.dumps({
        "version": "patch-v1", "baseline_head": fields["baseline_head"],
        "assignment_id": fields["assignment"]["assignment_id"], "operations": operations,
        **overrides,
    }).encode()


def _modify(content="replacement\n"):
    return {"kind": "modify", "path": "src/change.txt", "content": content}


def test_applies_text_changes_to_a_pinned_baseline_and_replays_idempotently(repo, request_fields):
    (repo / "src" / "change.txt").write_bytes(b"newer commit\n")
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "New HEAD")
    (repo / "outside.txt").write_bytes(b"dirty user file\n")
    payload = _payload(request_fields, [
        _modify("snowman ☃\n"),
        {"kind": "delete", "path": "src/remove.txt"},
        {"kind": "create", "path": "src/created.ignored", "content": ""},
    ])
    first = apply_managed_patch(**request_fields, payload=payload)
    assert first == apply_managed_patch(**request_fields, payload=payload)
    assert first == verify_patch_application(**request_fields, payload=payload)
    assert first.changed_paths == ("src/change.txt", "src/created.ignored", "src/remove.txt")
    assert first.digest.startswith("sha256:")
    assert (first.workspace / "src" / "change.txt").read_bytes() == "snowman ☃\n".encode()
    assert (first.workspace / "src" / "created.ignored").read_bytes() == b""
    assert not (first.workspace / "src" / "remove.txt").exists()
    assert (first.workspace / "outside.txt").read_bytes() == b"outside\n"
    assert (repo / "src" / "remove.txt").read_bytes() == b"remove\n"
    assert (repo / "outside.txt").read_bytes() == b"dirty user file\n"
    assert (repo / "src" / "change.txt").read_bytes() == b"newer commit\n"


@pytest.mark.parametrize("override", [
    {"assignment_id": "another-assignment"}, {"baseline_head": "1" * 40}, {"version": "patch-v2"},
    {"checks": []},
])
def test_refuses_unbound_or_unexpected_patch_fields(request_fields, override):
    with pytest.raises(WorkflowContractError, match="REFUSE_PATCH"):
        apply_managed_patch(**request_fields, payload=_payload(request_fields, [_modify()], **override))


@pytest.mark.parametrize("invalid", [
    {"kind": "create", "path": "../outside.txt", "content": "escape"},
    {"kind": "modify", "path": "outside.txt", "content": "out of scope"},
    {"kind": "modify", "path": "src/change.txt", "content": "overlap"},
    {"kind": "create", "path": "src/change.txt", "content": "exists"},
    {"kind": "create", "path": "src/new-parent/new.txt", "content": "missing parent"},
    {"kind": "delete", "path": "src/remove.txt", "content": "unexpected"},
    {"kind": "rename", "path": "src/remove.txt", "to_path": "src/new.txt"},
    {"kind": "modify", "path": ".git/config", "content": "Git metadata"},
])
def test_refuses_invalid_write_sets_without_publishing(repo, request_fields, invalid):
    with pytest.raises(WorkflowContractError, match="REFUSE_"):
        apply_managed_patch(**request_fields, payload=_payload(request_fields, [_modify(), invalid]))
    assert not list((request_fields["storage_root"] / "candidates").glob("*"))
    assert (repo / "src" / "change.txt").read_bytes() == b"old\n"


def test_refuses_duplicate_json_keys_and_non_utf8(request_fields):
    payload = _payload(request_fields, [_modify()]).replace(b'"version":', b'"version":"patch-v1","version":')
    for invalid in (payload, b"\xff", _payload(request_fields, [_modify("\ud800")])):
        with pytest.raises(WorkflowContractError, match="REFUSE_PATCH"):
            apply_managed_patch(**request_fields, payload=invalid)


def test_refuses_denied_paths_and_other_assignments(request_fields):
    payload = _payload(request_fields, [_modify()])
    with pytest.raises(WorkflowContractError, match="overlapping assignment"):
        apply_managed_patch(**request_fields, payload=payload, other_assignments=[{"exclusive_paths": ["src/"]}])
    request_fields["permissions"]["denied_paths"] = ["src/change.txt"]
    with pytest.raises(WorkflowContractError, match="outside assignment"):
        apply_managed_patch(**request_fields, payload=payload)


def test_ignores_git_environment_and_refuses_symlink_baseline(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "missing"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "bad-index"))
    blob = _git(repo, "hash-object", "-w", "--stdin", input="outside.txt")
    _git(repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},src/link")
    _git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "Link")
    with pytest.raises(WorkflowContractError, match="unsupported Git tree"):
        capture_patch_baseline(repo, storage_root=tmp_path / "broker")


def test_refuses_storage_overlapping_tracked_source_or_git_metadata(repo):
    for location in (repo, repo / "src", repo / ".git" / "broker"):
        with pytest.raises(WorkflowContractError, match="patch storage overlaps"):
            capture_patch_baseline(repo, storage_root=location)


def test_rejects_no_op_change(request_fields):
    with pytest.raises(WorkflowContractError, match="changes differ"):
        apply_managed_patch(**request_fields, payload=_payload(request_fields, [_modify("old\n")]))


def test_partial_io_failure_cleans_workspace_and_retry_succeeds(request_fields, monkeypatch):
    payload = _payload(request_fields, [_modify(), {"kind": "create", "path": "src/new.txt", "content": "new"}])
    with monkeypatch.context() as failure:
        def fail_write(path, content):
            raise OSError("simulated write failure")

        failure.setattr(workflow_patch, "_write", fail_write)
        with pytest.raises(WorkflowContractError, match="could not apply"):
            apply_managed_patch(**request_fields, payload=payload)
    assert not list((request_fields["storage_root"] / "candidates").glob("*"))
    created = apply_managed_patch(**request_fields, payload=payload)
    assert created == verify_patch_application(**request_fields, payload=payload)


def test_reverification_refuses_missing_candidate_changed_bytes_and_ignored_extras(request_fields):
    payload = _payload(request_fields, [_modify()])
    with pytest.raises(WorkflowContractError, match="could not verify"):
        verify_patch_application(**request_fields, payload=payload)
    first = apply_managed_patch(**request_fields, payload=payload)
    (first.workspace / "surprise.ignored").write_bytes(b"unexpected")
    with pytest.raises(WorkflowContractError, match="changes differ"):
        verify_patch_application(**request_fields, payload=payload)
    (first.workspace / "surprise.ignored").unlink()
    (first.workspace / "src" / "change.txt").write_bytes(b"tampered")
    for action in (apply_managed_patch, verify_patch_application):
        with pytest.raises(WorkflowContractError, match="file data differs"):
            action(**request_fields, payload=payload)


def test_concurrent_identical_patches_publish_once(request_fields):
    payload = _payload(request_fields, [_modify()])
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(apply_managed_patch, **request_fields, payload=payload)
        second = pool.submit(apply_managed_patch, **request_fields, payload=payload)
        assert first.result() == second.result()
    assert len(list((request_fields["storage_root"] / "candidates").iterdir())) == 1


def test_reverification_refuses_git_configuration_and_index_changes(request_fields):
    payload = _payload(request_fields, [_modify()])
    published = apply_managed_patch(**request_fields, payload=payload)
    workflow_patch._git(published.workspace, "update-index", "--assume-unchanged", "outside.txt")
    with pytest.raises(WorkflowContractError, match="Git index has changed"):
        verify_patch_application(**request_fields, payload=payload)
    workflow_patch._git(published.workspace, "update-index", "--no-assume-unchanged", "outside.txt")
    workflow_patch._git(published.workspace, "config", "--local", "status.showUntrackedFiles", "no")
    with pytest.raises(WorkflowContractError, match="Git configuration differs"):
        verify_patch_application(**request_fields, payload=payload)
