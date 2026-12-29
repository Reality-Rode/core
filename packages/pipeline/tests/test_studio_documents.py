"""Studio project document decisions exercise the real broker with an offline transport."""

from datetime import UTC, datetime, timedelta
import json

import pytest

from pipeline import studio_documents as documents, workflow_access, workflow_project as project
from pipeline.drafter import StudioProvider
from pipeline.org_context import resolve_org
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_store import read_run, snapshot_digest, write_run
from test_managed_team_identity import _set_teams, _team
from test_workflow_access import _fixture
from test_workflow_approvals import _Studio
from test_workflow_references import Capture, config, git, repo


@pytest.fixture
def studio(repo, tmp_path, monkeypatch):
    root, revision = repo
    rollout = _fixture(root, monkeypatch)
    profile = tmp_path / "profile"
    profile.mkdir(mode=0o700)
    rollout.replace(profile / "workflow-access.json")
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    monkeypatch.setattr(workflow_access, "_access_path", lambda: profile / "workflow-access.json")
    workflow = root / "knowledge" / "workflows" / "managed.md"
    content = workflow.read_text(encoding="utf-8").splitlines()
    spec = json.loads(content[1])
    spec["steps"].append({**spec["steps"][0], "step_id": "second"})
    content[1] = json.dumps(spec)
    workflow.write_text("\n".join(content) + "\n", encoding="utf-8")
    org = resolve_org(root)
    _set_teams(org, _team("studio"))
    capture = Capture()
    access = workflow_access.WorkflowAccess(org)
    controller = access.controller(codex_connection=lambda _: capture)
    controller.start("test-run", "Implement a synthetic example", "managed", team_id="studio")
    return access, controller, capture, revision, profile / "workflow-access.json"


def request(studio, action, *, model="fixture-model", **options):
    payload = documents.studio_documents(studio[0].org, {"id": "test-run", "action": action, **options},
                                         model=model)
    return payload["approvals" if action == "list" else "documents"]


def dispatch(studio, *, model="fixture-model"):
    _, controller, _, _, _ = studio
    return controller.dispatch("test-run", expected_version=controller.inspect("test-run")["version"],
                               provider=provider_binding("default", "codex-local", model))


def approve(studio, **selection):
    preview = request(studio, "preview", **selection)
    return request(studio, "approve", version=preview["version"], **selection)


def test_explicit_document_approval_consumed_by_broker_and_protects_later_handoff(studio):
    access, controller, capture, revision, rollout = studio
    with controller.store.transaction() as db:
        legacy = read_run(db, "test-run")
        del legacy["team_id"]
        legacy["snapshot_digest"] = snapshot_digest(legacy["spec"], legacy["baseline_digest"], None)
        write_run(db, legacy)
    original = rollout.read_bytes()
    selected = {"paths": ["Design guide.md"]}
    preview = request(studio, "preview", **selected)
    run = controller.inspect("test-run")
    assignment = {"run_id": "test-run", "organization_id": "default",
                  "step_id": "first", "role_id": "role-first", "agent_id": "role-first", "attempt": 1, "revision": 1,
                  "provider": provider_binding("default", "codex-local", "fixture-model")}
    assert access.live_read(run, assignment) is None
    assert preview["revision"] == revision and preview["attempt"] == 1
    assert preview["files"][0]["path"] == "Design guide.md"
    assert "Movement example" not in json.dumps(preview)
    approved = request(studio, "approve", version=preview["version"], **selected)
    assert request(studio, "preview") == approved
    assert approved["approved"] and approved["version"] != preview["version"]
    (access.org.target_repo_root / "Design guide.md").write_text("Different working copy", encoding="utf-8")
    dispatch(studio)
    assert "Movement example" in capture.turns[0][0]["project_sources"][0]["text"]
    assert "Different working copy" not in str(capture.turns)
    assert not request(studio, "revoke", version=approved["version"])["approved"]
    with pytest.raises(ValueError, match="approved live recipient"):
        dispatch(studio)
    with pytest.raises(ValueError, match="explicitly accept"):
        request(studio, "preview", paths=["Design guide.md"])
    next_worker = approve(studio, accept_handoffs=True)
    assert next_worker["protected"] and not next_worker["files"] and next_worker["accept_handoffs"]
    dispatch(studio)
    assert "project_sources" not in capture.turns[-1][0]
    assert capture.turns[-1][0]["inputs"]
    assert rollout.read_bytes() == original


@pytest.mark.parametrize("options", [
    {"paths": ["../outside.md"]}, {"paths": ["sensitive.md"]}, {"paths": ["missing.md"]},
    {"paths": ["Design guide.md", "design guide.md"]}, {"minutes": True}, {"minutes": 61},
    {"revision": "HEAD~1"}, {"agent_id": "role-first"}, {"worker_id": "unlisted"},
    {"provider": "mock"}, {"team_id": "elsewhere"}, {"paths": ["brief.pdf"]},
    {"id": "a" * 257}, {"id": " "}, {"worker_id": "review\x00docs"},
    {"id": "Bearer " + "a" * 20},
])
def test_refuses_invalid_selection_and_client_authority(studio, options):
    with pytest.raises(ValueError, match="^REFUSE_INPUT"):
        request(studio, "preview", **{"paths": ["Design guide.md"], **options})


def test_preview_stale_after_head_or_selection_changes(studio):
    access, _, _, _, _ = studio
    root = access.org.target_repo_root
    preview = request(studio, "preview", paths=["Design guide.md"])
    with pytest.raises(ValueError, match="preview the current"):
        request(studio, "approve", paths=["Studies/draft/motion.csv"], version=preview["version"])
    git(root, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "--allow-empty", "-qm", "advance")
    with pytest.raises(ValueError, match="preview the current"):
        request(studio, "approve", paths=["Design guide.md"], version=preview["version"], revision=preview["revision"])


def test_revocation_consumes_version_and_prevents_delivery(studio):
    approval = approve(studio, paths=["Design guide.md"])
    with pytest.raises(ValueError, match="preview the current"):
        request(studio, "revoke", version="0" * 32)
    request(studio, "revoke", version=approval["version"])
    with pytest.raises(ValueError, match="preview the current"):
        request(studio, "approve", version=approval["version"], paths=["Design guide.md"])
    dispatch(studio)
    assert "project_sources" not in studio[2].turns[0][0]


def test_stored_grant_can_be_listed_and_revoked_after_run_advances(studio, monkeypatch):
    access, controller, _, _, _ = studio
    assert request(studio, "list", model=None) == []
    original = approve(studio, paths=["Design guide.md"])
    initial_run = controller.inspect("test-run")
    assignment = {
        "run_id": "test-run", "organization_id": "default", "team_id": "studio", "step_id": "first",
        "role_id": "role-first", "agent_id": "role-first", "attempt": 1, "revision": 1,
        "provider": provider_binding("default", "codex-local", "fixture-model"),
    }
    dispatch(studio)
    assert controller.inspect("test-run")["active_step_id"] == "second"
    assert request(studio, "list", model=None, worker_id="different") == []
    assert request(studio, "list", model=None, id="other-run") == []
    with monkeypatch.context() as no_operator:
        no_operator.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        with pytest.raises(ValueError, match="REFUSE_OPERATOR"):
            request(studio, "list", model=None)
    (approval,) = request(studio, "list", model=None, worker_id="role-first")
    assert approval == original
    assert access.live_read(initial_run, assignment) is not None
    assert not request(studio, "revoke", model=None, version=approval["version"])["approved"]
    assert access.live_read(initial_run, assignment) is None
    assert request(studio, "list", model=None) == []


def test_existing_manual_collision_and_model_mismatch_fail_closed(studio):
    access, controller, capture, revision, rollout = studio
    approval = approve(studio, paths=["Design guide.md"])
    with pytest.raises(ValueError, match="REFUSE_MODEL"):
        dispatch(studio, model="different-model")
    assert request(studio, "preview", model="different-model") == approval
    snapshot = project.prepare(access.org.target_repo_root, access.live_input_root(), revision,
                               ["Design guide.md"], [], {})
    config(rollout, [{
        "team_id": "studio", "workflow_id": "managed", "run_id": "test-run", "step_id": "first",
        "role_id": "role-first", "agent_id": "role-first", "attempt": 1, "revision": 1,
        "model": "fixture-model", "catalog_sha256": snapshot["catalog_sha256"], "selection": "all",
        "snapshot_digest": controller.inspect("test-run")["snapshot_digest"],
        "expires_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
    }])
    with pytest.raises(ValueError, match="local configuration grant"):
        request(studio, "preview", paths=["Design guide.md"])
    with pytest.raises(ValueError, match="overlapping manual and Studio"):
        dispatch(studio)
    assert not capture.turns
    request(studio, "revoke", version=approval["version"])
    dispatch(studio)
    assert capture.turns[0][0]["project_sources"]


def test_operator_proof_and_legacy_team_resolution(studio, monkeypatch):
    access, controller, _, _, _ = studio
    with monkeypatch.context() as no_operator:
        no_operator.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        with pytest.raises(ValueError, match="REFUSE_OPERATOR"):
            request(studio, "preview", paths=["Design guide.md"])
    with controller.store.transaction() as db:
        run = read_run(db, "test-run")
        del run["team_id"]
        run["snapshot_digest"] = snapshot_digest(run["spec"], run["baseline_digest"], None)
        write_run(db, run)
    approved = approve(studio, paths=["Design guide.md"])
    assert approved["team_id"] == "studio"
    _set_teams(access.org, _team("studio"), _team("another"))
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        dispatch(studio)


def test_expired_grant_refuses_before_contact(studio):
    access, _, capture, _, _ = studio
    approval = approve(studio, paths=["Design guide.md"])
    ledger = documents.Ledger.for_org(access.org)
    file = ledger.root / "ledger.json"
    saved = json.loads(file.read_bytes())
    expired = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    for entry in saved["entries"].values():
        entry["approval"]["grant"]["expires_at"] = expired
        entry["approval"]["metadata"]["expires_at"] = expired
    file.write_text(json.dumps(saved), encoding="utf-8")
    assert not request(studio, "preview")["approved"]
    (stored,) = request(studio, "list", model=None)
    assert not stored["approved"] and stored["expires_at"] == expired
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        dispatch(studio)
    assert not capture.turns
    request(studio, "revoke", version=approval["version"])
    dispatch(studio)
    assert "project_sources" not in capture.turns[0][0]


def test_policy_drift_refuses_preview_and_approve_without_changing_run(studio):
    access, controller, _, _, _ = studio
    preview = request(studio, "preview", paths=["Design guide.md"])
    original_run = controller.inspect("test-run")
    role = access.org.knowledge_dir / "role-first.md"
    role.write_text(role.read_text(encoding="utf-8") + "\nChanged role instructions.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="^REFUSE_POLICY"):
        request(studio, "preview", paths=["Design guide.md"])
    with pytest.raises(ValueError, match="^REFUSE_POLICY"):
        request(studio, "approve", paths=["Design guide.md"], version=preview["version"])
    assert controller.inspect("test-run") == original_run


def test_named_studio_provider_approves_legacy_run_against_separate_repository(tmp_path, monkeypatch):
    fixture = _Studio(tmp_path, monkeypatch)
    git(fixture.project, "init", "-q")
    (fixture.project / "Studio guide.md").write_bytes(b"Named organization fixture source")
    git(fixture.project, "add", "Studio guide.md")
    git(fixture.project, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    workflow = fixture.org.knowledge_dir / "workflows" / "managed.md"
    lines = workflow.read_text(encoding="utf-8").splitlines()
    spec = json.loads(lines[1])
    paths = ["src/review/"]
    spec["steps"][0].update(exclusive_paths=paths, workers=[{"id": "review_docs", "assigned_paths": paths}])
    lines[1] = json.dumps(spec)
    workflow.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _set_teams(fixture.org, _team("creative"), _team("other"))
    capture = Capture()
    access = workflow_access.WorkflowAccess(fixture.org)
    controller = access.controller(codex_connection=lambda _: capture)
    run_id = "Release_2026"
    assert controller.start(run_id, "Implement a named project fixture", "managed")["team_id"] is None
    with controller.store.transaction() as db:
        legacy = read_run(db, run_id)
        del legacy["team_id"]
        write_run(db, legacy)
    _set_teams(fixture.org, _team("creative"))
    provider = StudioProvider(fixture.engine)
    provider.models["studio"] = "fixture-model"
    selection = {"id": run_id, "worker_id": "review_docs", "paths": ["Studio guide.md"]}
    preview = provider.request("studio", "workflow/documents", {**selection, "action": "preview"})
    assert preview["ok"] and preview["documents"]["team_id"] == "creative"
    assert preview["documents"]["revision"] == git(fixture.project, "rev-parse", "HEAD")
    approved = provider.request("studio", "workflow/documents", {
        **selection, "action": "approve", "version": preview["documents"]["version"],
    })
    assert approved["ok"] and approved["documents"]["approved"]
    for identifier in ("release_2026", "X" * 256):
        lookup = provider.request("studio", "workflow/documents", {"action": "list", "id": identifier})
        assert lookup["ok"] and lookup["approvals"] == []
    controller.dispatch(run_id, expected_version=1, worker_id="review_docs",
                        provider=provider_binding("studio", "codex-local", "fixture-model"))
    assert capture.turns[0][0]["project_sources"][0]["text"] == "Named organization fixture source"
