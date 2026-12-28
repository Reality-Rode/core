import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.workflow_guard import (
    build_assignment_pack,
    inspect_broker_changes,
    validate_broker_operations,
    validate_result_envelope,
)
from pipeline.workflow_spec import WorkflowContractError

FIXTURES = Path(__file__).parent / "fixtures" / "workflow_v2"


@pytest.fixture
def assignment():
    return json.loads((FIXTURES / "assignment.json").read_text(encoding="utf-8"))


@pytest.fixture
def result():
    return json.loads((FIXTURES / "result.json").read_text(encoding="utf-8"))


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "original.py").write_text("original", encoding="utf-8")
    (root / "outside.py").write_text("protected", encoding="utf-8")
    return root


def _note(root, identifier, kind, body="", fields=""):
    (root / f"{identifier}.md").write_text(
        f"---\nid: {identifier}\ntype: {kind}\n{fields}---\n{body}\n", encoding="utf-8",
    )


def _pack(root, assignment, **options):
    return build_assignment_pack(
        root, assignment=assignment, role_id="implementer", task="edit fixture", **options,
    )


def test_pack_preserves_mandatory_notes_and_seals_effective_permissions(tmp_path, assignment):
    assignment["required_policy_ids"] = ["policy-auth"]
    _note(tmp_path, "implementer", "role", fields="required_ids: [policy-assigned-paths]\nallowed_tags: [code]\nforbidden: [shell]\n")
    _note(tmp_path, "policy-assigned-paths", "policy")
    _note(tmp_path, "policy-auth", "policy")
    _note(tmp_path, "policy-organization", "policy")
    _note(tmp_path, "optional", "note", body="optional " * 1000, fields="tags: [code]\n")
    restrictions = [
        {"allowed_actions": ["read", "propose_patch", "shell"], "allowed_paths": ["src/editor/"],
         "required_policy_ids": ["policy-organization"]},
        {"denied_actions": ["propose_patch"], "denied_paths": ["src/editor/private.py"]},
    ]
    pack = _pack(tmp_path, assignment, max_pack_bytes=2500, restrictions=restrictions)
    assert pack["injected_ids"] == ["implementer", "policy-assigned-paths", "policy-auth", "policy-organization"]
    assert "optional" in pack["omitted_ids"]
    assert pack["permissions"] == {
        "allowed_actions": ["read"], "exclusive_paths": ["src/editor/"], "denied_paths": ["src/editor/private.py"],
    }
    assert _pack(tmp_path, assignment, max_pack_bytes=2500, restrictions=restrictions) == pack
    digest = pack.pop("pack_digest")
    packed = json.dumps(pack, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    assert digest == "sha256:" + hashlib.sha256(packed).hexdigest()
    assignment["exclusive_paths"].clear()
    assert pack["assignment"]["exclusive_paths"] == ["src/"]


@pytest.mark.parametrize("fields", [None, "effective_to: 2000-01-01\n"])
def test_pack_refuses_missing_or_inactive_policy_by_id(tmp_path, assignment, fields):
    _note(tmp_path, "implementer", "role")
    assignment["required_policy_ids"] = ["policy-auth"]
    if fields is not None:
        _note(tmp_path, "policy-auth", "policy", fields=fields)
    with pytest.raises(WorkflowContractError, match="policy-auth"):
        _pack(tmp_path, assignment, max_pack_bytes=4096)


def test_pack_refuses_budget_that_cannot_fit_required_policy(tmp_path, assignment):
    _note(tmp_path, "implementer", "role")
    _note(tmp_path, "policy-auth", "policy", body="required " * 500)
    assignment["required_policy_ids"] = ["policy-auth"]
    with pytest.raises(WorkflowContractError, match="pack byte budget.*policy-auth"):
        _pack(tmp_path, assignment, max_pack_bytes=1600, budget_notes=0)


@pytest.mark.parametrize("path", [
    "../outside.py", "src/../outside.py", "/outside.py", "C:outside.py",
    "src//outside.py", "src/original.py:alternate", "src/original.py.", "src/CON",
    "src/short~1", "outside.py",
])
def test_broker_refuses_unsafe_batch_before_writes(workspace, assignment, path):
    operations = [{"kind": "modify", "path": "src/original.py"}, {"kind": "create", "path": path}]
    with pytest.raises(WorkflowContractError, match="REFUSE_POLICY"):
        validate_broker_operations(workspace, assignment=assignment, operations=operations)
    assert (workspace / "src" / "original.py").read_text(encoding="utf-8") == "original"
    assert (workspace / "outside.py").read_text(encoding="utf-8") == "protected"
    assert sorted(item.name for item in (workspace / "src").iterdir()) == ["original.py"]


def test_broker_checks_rename_destination_and_allows_exact_in_scope_rename(workspace, assignment):
    operation = {"kind": "rename", "path": "src/original.py", "to_path": "outside-new.py"}
    with pytest.raises(WorkflowContractError, match="outside assignment scope"):
        validate_broker_operations(workspace, assignment=assignment, operations=[operation])
    assert not (workspace / "outside-new.py").exists()
    operation["to_path"] = "src/new.py"
    assert validate_broker_operations(workspace, assignment=assignment, operations=[operation]) == [
        "src/new.py", "src/original.py",
    ]


def test_broker_refuses_casefolded_claim_overlap_and_honors_windows_scope(workspace, assignment):
    operation = {"kind": "modify", "path": "src/original.py"}
    with pytest.raises(WorkflowContractError, match="overlapping assignment claims"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[operation],
            other_assignments=[{"exclusive_paths": ["SrC\\ORIGINAL.py"]}],
        )
    operation["path"] = "SRC/ORIGINAL.PY"
    if os.name == "nt":
        assert validate_broker_operations(workspace, assignment=assignment, operations=[operation]) == [
            "SRC/ORIGINAL.PY",
        ]
    else:
        with pytest.raises(WorkflowContractError, match="outside assignment scope"):
            validate_broker_operations(workspace, assignment=assignment, operations=[operation])


def test_broker_denials_narrow_assignment(workspace, assignment):
    operation = {"kind": "modify", "path": "src/original.py"}
    with pytest.raises(WorkflowContractError, match="outside assignment scope"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[operation],
            restrictions=[{"allowed_paths": ["src/original.py"]}, {"denied_paths": ["SRC/"]}],
        )
    with pytest.raises(WorkflowContractError, match="may not propose"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[operation],
            restrictions=[{"denied_actions": ["edit-code"]}],
        )


@pytest.mark.parametrize("path", [
    "DATA/org/store.sqlite", ".GiT/config", "DASHBOARD/PUBLIC/DATA/events.json",
    "packages/pipeline/src/pipeline/workflow_controller.py",
])
def test_broker_protects_controller_and_evidence_even_if_claimed(workspace, assignment, path):
    assignment["exclusive_paths"] = [path]
    with pytest.raises(WorkflowContractError, match="outside assignment scope"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[{"kind": "create", "path": path}],
        )


def test_broker_refuses_symlinks_even_when_target_is_in_scope(workspace, assignment, monkeypatch):
    link = workspace / "src" / "link.py"
    try:
        link.symlink_to(workspace / "src" / "original.py")
    except OSError as exc:
        if os.name != "nt" or exc.winerror != 1314:
            raise
        original = Path.lstat

        def lstat(path):
            if path == link:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return original(path)

        monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(WorkflowContractError, match="link or reparse point"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[{"kind": "modify", "path": "src/link.py"}],
        )


def test_broker_refuses_directory_junction(workspace, assignment, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    gateway = workspace / "src" / "gateway"
    if os.name == "nt":
        import _winapi

        try:
            _winapi.CreateJunction(str(outside), str(gateway))
        except PermissionError as exc:
            if exc.winerror not in (5, 1314):
                raise
            original = Path.lstat

            def lstat(path):
                if path == gateway:
                    return SimpleNamespace(
                        st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    )
                return original(path)

            monkeypatch.setattr(Path, "lstat", lstat)
    else:
        gateway.symlink_to(outside, target_is_directory=True)
    with pytest.raises(WorkflowContractError, match="link or reparse point"):
        validate_broker_operations(
            workspace, assignment=assignment, operations=[{"kind": "create", "path": "src/gateway/escape.py"}],
        )
    assert list(outside.iterdir()) == []


def _git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, text=True, capture_output=True, check=True,
    ).stdout.strip()


def test_broker_detects_ignored_extra_and_inspects_renames(workspace, assignment):
    _git(workspace, "init")
    _git(workspace, "config", "user.name", "Fixture")
    _git(workspace, "config", "user.email", "fixture@example.test")
    (workspace / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-m", "Fixture")
    baseline = _git(workspace, "rev-parse", "HEAD")
    operation = {"kind": "rename", "path": "src/original.py", "to_path": "src/new.py"}
    paths = validate_broker_operations(workspace, assignment=assignment, operations=[operation])
    (workspace / operation["path"]).rename(workspace / operation["to_path"])
    _git(workspace, "add", "--all")
    assert inspect_broker_changes(workspace, baseline_head=baseline, expected_paths=paths) == paths
    (workspace / "ignored.tmp").write_text("extra", encoding="utf-8")
    with pytest.raises(WorkflowContractError, match="changes differ"):
        inspect_broker_changes(workspace, baseline_head=baseline, expected_paths=paths)


def test_result_uses_trusted_assignment_and_strips_worker_authority(assignment, result):
    result.update({"exclusive_paths": ["outside.py"], "organization_id": "spoof", "revision": 1})
    result["checks"][0]["required"] = False
    clean = validate_result_envelope(result, assignment=assignment, output_contract="patch-v1")
    assert clean["assignment_id"] == assignment["assignment_id"]
    assert clean["revision"] == 1
    assert clean["checks"][0]["required"] is True
    assert clean["artifacts"][0]["digest"] == "sha256:" + "b" * 64
    assert {"exclusive_paths", "organization_id", "worker_claimed_role", "worker_claimed_verdict"}.isdisjoint(clean)


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(assignment_id="another-assignment"),
    lambda r: r.update(output_contract_version="review-v1"),
    lambda r: r.update(revision=2),
    lambda r: r["artifacts"][0].update(immutable=False),
    lambda r: r["artifacts"][0].update(sha256="1234"),
    lambda r: r.update(checks=[]),
    lambda r: r["checks"][0].update(exit_code=False),
    lambda r: r["checks"][0].update(exit_code=None, observed_result="unknown"),
    lambda r: r["checks"][0].update(evidence_digest="forged"),
    lambda r: r["checks"].append(r["checks"][0].copy()),
    lambda r: r["usage"].update(input_tokens=False),
])
def test_result_rejects_invalid_envelope(assignment, result, mutate):
    mutate(result)
    with pytest.raises(WorkflowContractError, match="REFUSE_RESULT"):
        validate_result_envelope(result, assignment=assignment, output_contract="patch-v1")


def test_result_can_carry_failed_evidence_and_unavailable_usage(assignment, result):
    del result["usage"]
    result["checks"][0].update(exit_code=1, observed_result="fail")
    clean = validate_result_envelope(result, assignment=assignment, output_contract={"version": "patch-v1"})
    assert clean["checks"][0]["observed_result"] == "fail"
    assert clean["usage"]["status"] == "unavailable"
