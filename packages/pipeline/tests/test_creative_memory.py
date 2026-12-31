from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

import pytest

from pipeline import creative_memory, operator_store, workflow_access
from pipeline.creative_memory import CreativeMemory, CreativeMemoryError
from pipeline.org_context import resolve_org


def _granted(number=1, **changes):
    return {
        "plan_id": f"{number:064x}", "pair_id": "t1-r1",
        "granted_by": "Fixture operator", "granted_at": "2026-01-02T03:04:05Z",
        "use": "operator-reference", **changes,
    }


def _example(number=1, *, topic="movement", expiry=None):
    return {
        "plan_id": f"{number:064x}",
        "pair_id": "t1-r1",
        "topic": topic,
        "brief": f"Synthetic creative brief {number}",
        "applicability": "A synthetic comparison",
        "owner": "Fixture operator",
        "expires_at": expiry or (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "permission": _granted(number),
        "reason": "Synthetic operator judgment",
        "preference": "A",
        "alternatives": {
            "A": {"revision": "a" * 40, "build_sha256": "b" * 64, "evidence_sha256": "c" * 64,
                  "accepted": True, "summary": "Synthetic A"},
            "B": {"revision": "d" * 40, "build_sha256": "e" * 64, "evidence_sha256": "f" * 64,
                  "accepted": False, "summary": "Synthetic B"},
        },
    }


class _Fixture:
    def __init__(self, base, monkeypatch):
        self.base = base
        self.engine = base / "engine"
        self.profile = base / "local-profile"
        self.project = base / "project"
        for directory in (self.engine, self.profile, self.project):
            directory.mkdir(mode=0o700)
        self.access = self.profile / "workflow-access.json"
        self.access.touch(mode=0o600)
        self.token = "42" * 32
        self.rollout = {"version": 1, "organizations": []}
        monkeypatch.setattr(workflow_access, "_profile_directory", lambda: self.profile)
        monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", self.token)

    def manifest(self, name, *, engine=None, project=None):
        engine = engine or self.engine
        directory = engine / "orgs" / name
        directory.mkdir(parents=True, exist_ok=True)
        manifest = directory / "org.yaml"
        manifest.write_text(json.dumps({
            "id": name, "name": name,
            "target_repo": {"path": str(project or self.project)},
        }), encoding="utf-8")
        return manifest

    def authorize(self, name, project=None):
        project = project or self.project
        self.rollout["organizations"].append({
            "organization_id": name,
            "repository_id": str(project.resolve()),
            "operator_token_sha256": hashlib.sha256(self.token.encode("ascii")).hexdigest(),
            "enabled": True,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        })
        self.save_rollout()

    def save_rollout(self):
        self.access.write_text(json.dumps(self.rollout), encoding="utf-8")

    def store(self, name="studio", *, engine=None):
        return CreativeMemory(resolve_org(engine or self.engine, name))

    def ledger(self):
        (path,) = (self.profile / "creative-memory").glob("*/ledger.json")
        return path


@pytest.fixture
def project(tmp_path, monkeypatch):
    fixture = _Fixture(tmp_path, monkeypatch)
    fixture.manifest("studio")
    fixture.authorize("studio")
    return fixture


def test_supersession_withdrawal_and_restart(project):
    store = project.store()
    original = _example()
    created = store.remember(original)
    assert created.keys() == {"memory_id", "version", "status"}
    assert created["version"] == 1
    assert created["status"] == "active"
    memory_id = created["memory_id"]
    (active,) = project.store().recall("movement")
    assert active == {
        **original, **created, "visibility": "operator",
        "created_at": active["created_at"], "updated_at": active["created_at"],
    }
    assert store.recall("other") == []
    with pytest.raises(CreativeMemoryError):
        store.remember(original)
    with pytest.raises(CreativeMemoryError):
        store.supersede(memory_id, 1, {**original, "reason": "Edited old reason"})
    replacement = _example(2, topic="layout")
    replacement["alternatives"]["B"]["revision"] = "1" * 40
    superseded = store.supersede(memory_id, 1, replacement)
    assert superseded == {**created, "version": 2}
    assert store.recall("movement") == []
    (active,) = project.store().recall("layout")
    assert active["memory_id"] == memory_id
    assert active["version"] == 2
    assert active["alternatives"] == replacement["alternatives"]
    assert active["brief"] == replacement["brief"]
    assert original["brief"] not in project.ledger().read_text(encoding="utf-8")
    assert original["plan_id"] not in project.ledger().read_text(encoding="utf-8")
    with pytest.raises(CreativeMemoryError):
        store.withdraw(memory_id, 1)
    withdrawn = project.store().withdraw(memory_id, 2)
    assert withdrawn == {**superseded, "version": 3, "status": "withdrawn"}
    assert project.store().recall("layout") == []
    tombstone = project.ledger().read_text(encoding="utf-8")
    assert replacement["brief"] not in tombstone
    assert replacement["alternatives"]["B"]["summary"] not in tombstone
    for used in (original, replacement):
        with pytest.raises(CreativeMemoryError):
            project.store().remember(used)
    with pytest.raises(CreativeMemoryError):
        project.store().supersede(memory_id, 3, _example(3))


def test_expiry_scrubs_content_and_reserves_the_pair(project, monkeypatch):
    mark = datetime(2028, 1, 1, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return mark.astimezone(tz)

    monkeypatch.setattr(creative_memory, "datetime", Clock)
    expires = mark + timedelta(minutes=5)
    original = _example(expiry=expires.isoformat())
    created = project.store().remember(original)
    mark = expires
    assert project.store().recall("movement") == []
    assert original["brief"] not in project.ledger().read_text(encoding="utf-8")
    with pytest.raises(CreativeMemoryError):
        project.store().remember({**original, "expires_at": (expires + timedelta(days=1)).isoformat()})
    with pytest.raises(CreativeMemoryError):
        project.store().withdraw(created["memory_id"], created["version"])


def test_revalidation_and_scope_isolation(project, monkeypatch):
    store = project.store()
    original = _example()
    store.remember(original)
    project.manifest("second")
    project.authorize("second")
    assert project.store("second").recall("movement") == []
    project.store("second").remember(original)
    alternate_engine = project.base / "second-engine"
    project.manifest("studio", engine=alternate_engine)
    assert project.store(engine=alternate_engine).recall("movement") == []
    alternate_project = project.base / "second-project"
    alternate_project.mkdir()
    project.manifest("studio", project=alternate_project)
    project.authorize("studio", alternate_project)
    with pytest.raises(CreativeMemoryError):
        store.recall("movement")
    alternate = project.store()
    assert alternate.recall("movement") == []
    with monkeypatch.context() as denied:
        denied.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        with pytest.raises(CreativeMemoryError, match="authorized operator"):
            alternate.remember(original)
    project.rollout["organizations"][-1]["enabled"] = False
    project.save_rollout()
    with pytest.raises(CreativeMemoryError, match="authorized operator"):
        alternate.recall("movement")
    with pytest.raises(CreativeMemoryError):
        project.store("default").remember(original)


def test_copied_or_ambiguous_ledger_is_refused(project):
    project.store().remember(_example())
    original_ledger = project.ledger()
    raw = original_ledger.read_bytes()
    project.manifest("second")
    project.authorize("second")
    assert project.store("second").recall("movement") == []
    project.store("second").remember(_example(2))
    (copied,) = [entry for entry in original_ledger.parent.parent.glob("*/ledger.json")
                 if entry != original_ledger]
    copied.write_bytes(raw)
    with pytest.raises(CreativeMemoryError, match="unsafe"):
        project.store("second").recall("movement")
    copied.write_bytes(b'{"schema":1,"schema":1,"scope":[],"entries":{}}')
    with pytest.raises(CreativeMemoryError, match="unsafe"):
        project.store("second").recall("movement")


def test_private_permissions_required_before_staging_or_recall(project, monkeypatch):
    store = project.store()
    receipt = store.remember(_example())
    ledger = project.ledger()
    original = ledger.read_bytes()
    checked = []
    check = operator_store._stat

    def deny_private(path, *, directory=False, private=False):
        result = check(path, directory=directory, private=private)
        if private and path.name == denied:
            checked.append((path.name, result.st_size))
            raise ValueError("Insecure permissions")
        return result

    monkeypatch.setattr(operator_store, "_stat", deny_private)
    denied = "ledger.json"
    with pytest.raises(CreativeMemoryError):
        store.recall("movement")
    assert checked == [(denied, len(original))]
    denied = "ledger.pending"
    with pytest.raises(CreativeMemoryError):
        store.supersede(receipt["memory_id"], receipt["version"], _example(2))
    assert checked[-1] == (denied, 0)
    assert ledger.read_bytes() == original


def test_hardlinked_ledger_is_refused(project):
    project.store().remember(_example())
    ledger = project.ledger()
    duplicate = project.base / "duplicate"
    os.link(ledger, duplicate)
    previous = duplicate.read_bytes()
    with pytest.raises(CreativeMemoryError, match="unsafe"):
        project.store().remember(_example(2))
    assert duplicate.read_bytes() == previous


def test_failed_publication_preserves_entry_and_retry(project, monkeypatch):
    store = project.store()
    created = store.remember(_example())
    ledger = project.ledger()
    original = ledger.read_bytes()

    def fail_publication(staged, path):
        assert path == ledger
        assert staged.is_file()
        raise OSError("Synthetic publication failure")

    with monkeypatch.context() as failure:
        failure.setattr(operator_store, "_replace", fail_publication)
        with pytest.raises(CreativeMemoryError, match="unavailable"):
            store.withdraw(created["memory_id"], 1)
    assert ledger.read_bytes() == original
    assert not (ledger.parent / "ledger.pending").exists()
    assert store.withdraw(created["memory_id"], 1)["status"] == "withdrawn"
    assert project.store().recall("movement") == []


@pytest.mark.parametrize("field,value", [
    ("plan_id", True), ("pair_id", "t1-r0"), ("pair_id", "t5-r1"), ("pair_id", "t6-r3"),
    ("topic", "../movement"), ("owner", " " * 4),
    ("brief", "x" * 1001), ("applicability", ""), ("reason", 5), ("preference", ["A"]),
    ("expires_at", "2030-01-01T00:00:00-05:00"), ("expires_at", "2030-02-30T00:00:00Z"),
    ("expires_at", "2000-01-01T00:00:00Z"),
])
def test_invalid_examples_are_refused_without_echo(project, field, value):
    with pytest.raises(CreativeMemoryError) as refused:
        project.store().remember({**_example(), field: value})
    assert "Synthetic creative brief" not in str(refused.value)
    assert project.store().recall("movement") == []


def test_acceptance_and_versions_require_strict_types(project):
    malformed = _example()
    malformed["alternatives"]["A"]["accepted"] = 1
    with pytest.raises(CreativeMemoryError):
        project.store().remember(malformed)
    created = project.store().remember(_example())
    with pytest.raises(CreativeMemoryError):
        project.store().withdraw(created["memory_id"], True)


def test_concurrent_withdraw_and_supersede_resolve_one_expected_version(project):
    created = project.store().remember(_example())
    barrier = threading.Barrier(2)

    def edit(operation):
        store = project.store()
        barrier.wait(timeout=10)
        try:
            return operation(store)
        except CreativeMemoryError as refused:
            return str(refused)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = [
            executor.submit(edit, lambda store: store.withdraw(created["memory_id"], 1)),
            executor.submit(edit, lambda store: store.supersede(created["memory_id"], 1, _example(2))),
        ]
    results = [future.result() for future in outcomes]
    (committed,) = [result for result in results if isinstance(result, dict)]
    (refused,) = [result for result in results if isinstance(result, str)]
    assert committed["version"] == 2
    assert "requested version" in refused
    recalled = project.store().recall("movement")
    assert len(recalled) == (1 if committed["status"] == "active" else 0)


# Each call runs in its own process, so nothing survives in memory between steps.
_STEP = """
import json, sys
from pathlib import Path
from pipeline import workflow_access
from pipeline.creative_memory import CreativeMemory
from pipeline.org_context import resolve_org

engine, profile, organization, method, *args = json.loads(sys.argv[1])
workflow_access._profile_directory = lambda: Path(profile)
print(json.dumps(getattr(CreativeMemory(resolve_org(Path(engine), organization)), method)(*args)))
"""


def test_two_projects_save_retrieve_withdraw_across_restarts(project):
    other_project = project.base / "other-project"
    other_project.mkdir()
    project.manifest("other", project=other_project)
    project.authorize("other", other_project)

    def step(organization, method, *args):
        request = json.dumps([str(project.engine), str(project.profile), organization, method, *args])
        done = subprocess.run(
            [sys.executable, "-B", "-c", _STEP, request], capture_output=True, text=True, timeout=60, check=True,
        )
        return json.loads(done.stdout)

    # The same pair and topic in both projects, with different text.
    first = {**_example(), "brief": "First project brief"}
    second = {**_example(), "brief": "Second project brief"}
    receipt = step("studio", "remember", first)
    step("other", "remember", second)
    assert [row["brief"] for row in step("studio", "recall", "movement")] == ["First project brief"]
    assert [row["brief"] for row in step("other", "recall", "movement")] == ["Second project brief"]

    step("studio", "withdraw", receipt["memory_id"], receipt["version"])
    for _ in range(2):
        assert step("studio", "recall", "movement") == []
    assert [row["brief"] for row in step("other", "recall", "movement")] == ["Second project brief"]


def test_only_operator_commands_and_checks_can_read_examples():
    # Automated use stays off until the owner accepts the retrieval results. A new
    # reader, direct or through the operator command, must be added here on purpose.
    root = Path(creative_memory.__file__).resolve().parents[4]
    names = re.compile(r"\b(?:creative_memory|studio_memory|CreativeMemory)\b")
    folders = [*root.glob("packages/*/src"), *(root / name for name in (
        "integrations", "scripts", "dashboard/server", "dashboard/src", "dashboard/scripts",
    ))]
    assert all(folder.is_dir() for folder in folders)
    readers = {
        path.name for folder in folders for path in folder.rglob("*")
        if path.suffix in {".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".sh", ".ps1"} and path.is_file()
        and names.search(path.read_text(encoding="utf-8"))
    }
    assert readers == {"creative_memory.py", "studio_memory.py", "creative_memory_checks.py"}


@pytest.mark.parametrize("permission", [
    None, True, {}, {"granted_by": "Fixture operator"}, _granted(extra="field"),
    _granted(granted_by="Someone else"), _granted(granted_by=None),
    _granted(3), _granted(pair_id="t1-r2"),
    _granted(use="automated"), _granted(use=["operator-reference"]),
    _granted(granted_at="yesterday"), _granted(granted_at="2999-01-01T00:00:00Z"),
])
def test_saving_requires_the_named_owners_permission(project, permission):
    store = project.store()
    unpermitted = {**_example(), "permission": permission}
    without = {key: value for key, value in unpermitted.items() if key != "permission"}
    for refused in (unpermitted, without):
        with pytest.raises(CreativeMemoryError, match="permission"):
            store.remember(refused)
    created = store.remember(_example())
    with pytest.raises(CreativeMemoryError, match="permission"):
        store.supersede(created["memory_id"], 1, {**_example(2), "permission": permission})
    (active,) = project.store().recall("movement")
    assert active["version"] == 1 and active["permission"] == _granted()


def _forget_permission(project):
    """Rewrite the ledger as it was before permission was recorded."""
    path = project.ledger()
    ledger = json.loads(path.read_text(encoding="utf-8"))
    for entry in ledger["entries"].values():
        entry["example"].pop("permission")
    path.write_text(json.dumps(ledger), encoding="utf-8")


def test_earlier_examples_stay_hidden_until_permission_is_added(project):
    created = [project.store().remember(_example(number)) for number in (1, 2)]
    _forget_permission(project)
    store = project.store()
    assert store.recall("movement") == []
    waiting = store.pending()
    assert [{key: row[key] for key in receipt} for row, receipt in zip(waiting, created, strict=True)] == [
        {**receipt, "status": "needs_permission"} for receipt in created
    ]
    assert [(row["owner"], row["plan_id"], row["pair_id"], row["topic"]) for row in waiting] == [
        ("Fixture operator", f"{number:064x}", "t1-r1", "movement") for number in (1, 2)
    ]
    assert all(row.keys() == {*created[0], "owner", "plan_id", "pair_id", "topic", "expires_at"} for row in waiting)

    first, second = (receipt["memory_id"] for receipt in created)
    for version, permission in (
        (1, None), (1, _granted(granted_by="Someone else")), (1, _granted(use="automated")),
        (1, _granted(granted_at="2999-01-01T00:00:00Z")), (1, _granted(2)), (2, _granted()),
    ):
        with pytest.raises(CreativeMemoryError):
            store.permit(first, version, permission)
    assert store.recall("movement") == [] and store.pending() == waiting

    assert store.permit(first, 1, _granted()) == created[0]
    (active,) = project.store().recall("movement")
    assert active["memory_id"] == first and active["permission"] == _granted()
    with pytest.raises(CreativeMemoryError, match="already"):
        store.permit(first, 1, _granted())

    # A hidden example can still be withdrawn, and permission cannot bring it back.
    assert store.withdraw(second, 1)["status"] == "withdrawn"
    with pytest.raises(CreativeMemoryError):
        store.permit(second, 2, _granted(2))
    assert project.store().pending() == []


def test_altered_permission_in_the_ledger_is_refused(project):
    project.store().remember(_example())
    path = project.ledger()
    path.write_text(path.read_text(encoding="utf-8").replace("operator-reference", "automated"), encoding="utf-8")
    with pytest.raises(CreativeMemoryError):
        project.store().recall("movement")
