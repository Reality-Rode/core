"""Synthetic, isolated tests of live project authorization. No network or real provider."""
import json
import struct
import subprocess
import zlib
from datetime import UTC, datetime, timedelta

import pytest

from pipeline import workflow_access, workflow_project as project, workflow_references as refs
from pipeline.authoring import studio_workflow
from pipeline.dashboard_export import load_managed_workflow_traces
from pipeline.org_context import resolve_org
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_controller import provider_binding
from test_managed_team_identity import _team, _set_teams
from test_workflow_access import _fixture
from test_workflow_media import image


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def config(path, grants):
    raw = json.loads(path.read_bytes())
    raw["organizations"][0]["live_project_reads"] = grants
    path.write_text(json.dumps(raw), encoding="utf-8")


class Capture:
    def __init__(self):
        self.turns = []
        self.after_search = lambda: None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def status(self):
        return {"states": {"execution_permitted": True}}

    def run_turn(self, *, task_input, validate_result, **kwargs):
        if "before_send" in kwargs:
            kwargs["before_send"]()
        data = json.loads(task_input)
        self.turns.append((data, kwargs))
        if "catalog" in data:
            self.after_search()
            reply = {"reads": [{"index": 0, "query": "movement"}]}
        else:
            reply = {"action": "submit", "reject": None, "message": None, "submit": {
                "artifact_id": "report-" + str(len(self.turns)), "content": "See Design guide.md L31.", "finding_dispositions": [],
            }}
        return {"result": validate_result(reply),
                "usage": {"status": "available", "input_tokens": 7, "output_tokens": 4}}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    (root / "Design guide.md").write_text("# Rules\n" + "background\n" * 29 +
                                          "Movement example for the prototype.\n", encoding="utf-8")
    folder = root / "Studies" / "draft"
    folder.mkdir(parents=True)
    (folder / "motion.csv").write_bytes(b"heading,value\nsecond-source,5")
    (folder / "facts.json").write_bytes(b'{"a":true}')
    (folder / "notes.py").write_bytes(b"unreadable")
    (root / "unapproved.md").write_bytes(b"not part of this catalog")
    (root / "sensitive.md").write_bytes(b"Bearer " + b"X" * 19)
    (root / "art.png").write_bytes(image(struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0), zlib.compress(b"\0\0")))
    (root / "sketch.webp").write_bytes(b"synthetic original")
    (root / "brief.pdf").write_bytes(b"synthetic PDF original")
    (root / "brief.txt").write_bytes(b"Page 1. Approved summary")
    git(root, "add", ".")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "fixture")
    return root, git(root, "rev-parse", "HEAD")


@pytest.fixture
def setup(repo, tmp_path, monkeypatch, request):
    root, revision = repo
    path = _fixture(root, monkeypatch)
    if getattr(request, "param", "") == "two-steps":
        workflow = root / "knowledge" / "workflows" / "managed.md"
        body = workflow.read_text(encoding="utf-8").splitlines()
        metadata = json.loads(body[1])
        metadata["steps"].append({**metadata["steps"][0], "step_id": "second"})
        body[1] = json.dumps(metadata)
        workflow.write_text("\n".join(body) + "\n", encoding="utf-8")
    monkeypatch.setattr(workflow_access, "_authority_root", lambda: tmp_path / "authority")
    org = resolve_org(root)
    _set_teams(org, _team("creative"))
    access = WorkflowAccess(org)
    fake = Capture()
    controller = access.controller(codex_connection=lambda _: fake)
    run = controller.start("test-run", "Implement a sample task", "managed", team_id="creative")
    manifest = project.prepare(root, access.live_input_root(), revision, ["Design guide.md"], ["Studies"], {})
    grant = {"team_id": "creative", "workflow_id": "managed", "snapshot_digest": run["snapshot_digest"],
             "run_id": "test-run", "step_id": "first", "role_id": "role-first", "agent_id": "role-first",
             "attempt": 1, "revision": 1, "model": "selected-model", "catalog_sha256": manifest["catalog_sha256"],
             "selection": "search", "expires_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat()}
    config(path, [grant])
    return access, controller, fake, grant, path, manifest


def dispatch(controller):
    return controller.dispatch("test-run", expected_version=1,
                               provider=provider_binding("default", "codex-local", "selected-model"))


def test_live_selection_from_pinned_tree_and_private_assignment_audit(setup, repo):
    access, controller, fake, grant, path, manifest = setup
    root, revision = repo
    (root / "Design guide.md").write_bytes(b"different working tree content")
    result = dispatch(controller)
    search, delivery = fake.turns
    assert [row["path"] for row in search[0]["catalog"]] == [
        "Design guide.md", "Studies/draft/facts.json", "Studies/draft/motion.csv",
    ]
    assert "Movement example" not in str(search)
    sources = delivery[0]["project_sources"]
    assert len(sources) == 1 and sources[0]["lines"] == "16-31"
    assert "Movement example" in sources[0]["text"]
    assert "second-source" not in str(delivery)
    assert (root / "Design guide.md").read_bytes() == b"different working tree content"
    assert "Movement example" not in json.dumps(result)
    assert delivery[1]["timeout_seconds"] <= search[1]["timeout_seconds"]
    run = access.controller().inspect("test-run")
    assert next(iter(run["submissions"].values()))["usage"] == {
        "status": "available", "input_tokens": 14, "output_tokens": 8,
    }
    traces, _ = load_managed_workflow_traces([access.org.data_dir], org_id="default")
    assert traces[0]["attempts"][0]["project_sources"] == [{
        "path": "Design guide.md", "sha256": manifest["files"][0]["sha256"],
        "revision": revision, "lines": "16-31",
    }]
    assert "Movement example" not in json.dumps(traces)
    assert "Movement example" not in json.dumps(controller.store.list_events("test-run"))
    assert "Movement example" not in json.dumps(controller.store.list_outbox("test-run"))
    assert b"Movement example" not in controller.store.path.read_bytes()


def test_direct_image_and_document_renditions_are_explicit_and_inline(setup, repo):
    access, controller, fake, grant, path, _ = setup
    root, rev = repo
    catalog = project.prepare(root, access.live_input_root(), rev, ["sketch.webp", "brief.pdf"], [],
                              {"sketch.webp": "art.png", "brief.pdf": "brief.txt"})
    config(path, [{**grant, "selection": "all", "catalog_sha256": catalog["catalog_sha256"]}])
    dispatch(controller)
    ((data, kwargs),) = fake.turns
    assert data["project_sources"][0]["text"] == "Page 1. Approved summary"
    assert data["project_sources"][1]["image_number"] == 1
    assert kwargs["images"] == ((root / "art.png").read_bytes(),)
    assert "synthetic original" not in str(fake.turns)


@pytest.mark.parametrize("change", [
    {"step_id": "another"}, {"role_id": "role-other"}, {"agent_id": "other"}, {"attempt": 2},
    {"revision": 2}, {"run_id": "other"},
])
def test_other_assignment_has_no_catalog_or_project_content(setup, change):
    _, controller, fake, grant, path, _ = setup
    config(path, [{**grant, **change}])
    dispatch(controller)
    ((data, _),) = fake.turns
    assert "project_sources" not in data and "catalog" not in data


@pytest.mark.parametrize("change", [
    {"model": "other"}, {"team_id": "other"}, {"snapshot_digest": "wrong"}, {"workflow_id": "other"},
    {"expires_at": "2020-01-01T00:00:00Z"}, {"selection": "anything"}, {"attempt": True},
    {"catalog_sha256": "0" * 64}, {"unknown": "field"},
])
def test_invalid_or_drifted_grant_refuses_before_contact(setup, change):
    _, controller, fake, grant, path, _ = setup
    config(path, [{**grant, **change}])
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        dispatch(controller)
    assert not fake.turns


def test_grant_revoked_between_discovery_and_read_stops_delivery(setup):
    _, controller, fake, _, path, _ = setup
    fake.after_search = lambda: config(path, [])
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        dispatch(controller)
    assert len(fake.turns) == 1
    assert "Movement example" not in str(fake.turns)


def test_catalog_checks_read_action_denials_integrity_and_expiry(setup):
    access, _, _, grant, _, manifest = setup
    book = refs.Grant(access.live_input_root(), grant["catalog_sha256"], "search",
                      datetime.now(UTC) + timedelta(minutes=1), "creative")
    for permissions in [{"allowed_actions": [], "denied_paths": []},
                        {"allowed_actions": ["read"], "denied_paths": ["Studies/"]}]:
        with pytest.raises(ValueError, match="REFUSE_INPUT"):
            refs.catalog(book, permissions)
    (book.root / manifest["files"][0]["sha256"]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        refs.catalog(book, {"allowed_actions": ["read"], "denied_paths": []})


@pytest.mark.parametrize("name", ["../escape.md", "orgs/team/readme.md", "notes.py", ".git/config",
                                   "sensitive.md", "missing.md", "brief.pdf"])
def test_preparation_refuses_unsafe_or_unavailable_sources(repo, tmp_path, name):
    root, rev = repo
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        project.prepare(root, tmp_path / "library", rev, [name], [], {})


def test_picker_is_not_a_path_or_query_execution_interface():
    for row in [{"index": -1, "query": ""}, {"index": 1, "query": ""}, {"index": 0, "query": "q", "path": "x"},
                {"index": True, "query": ""}, {"index": 0, "query": "x" * 101}]:
        with pytest.raises(ValueError):
            refs.selection({"reads": [row]}, 1)
    doc = refs.Reference({"path": "a.txt"}, "sensitive unselected line")
    assert refs.retrieve([doc], [{"index": 0, "query": "no match"}])[0] == [{"path": "a.txt", "search_miss": True}]
    assert refs.public_sources([{"path": "../x", "sha256": "0" * 64, "revision": "1" * 40}]) == []


def test_catalog_cannot_borrow_a_parent_repository_or_ignore_rendition_denial(setup, repo):
    access, _, _, _, _, _ = setup
    root, rev = repo
    storage = access.live_input_root()
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        project.prepare(root / "Studies", storage, rev, ["draft/facts.json"], [], {})
    manifest = project.prepare(root, storage, rev, ["brief.pdf"], [], {"brief.pdf": "brief.txt"})
    for expiry, denied in [(1, ["brief.txt"]), (-1, [])]:
        grant = refs.Grant(storage, manifest["catalog_sha256"], "all",
                           datetime.now(UTC) + timedelta(minutes=expiry), "creative")
        with pytest.raises(ValueError, match="REFUSE_INPUT"):
            refs.catalog(grant, {"allowed_actions": ["read"], "denied_paths": denied})


@pytest.mark.parametrize("setup", ["two-steps"], indirect=True)
def test_handoffs_require_explicit_live_recipient_even_after_revocation(setup):
    access, controller, fake, grant, path, _ = setup
    dispatch(controller)
    config(path, [])
    run = controller.inspect("test-run")
    assert run["active_step_id"] == "second"
    studio = studio_workflow(access.org, "workflow/run", {"id": "test-run"},
                             codex_connection=lambda _: fake, model=None)["run"]
    assert "messages" not in studio and "accepted" not in studio
    for provider in [provider_binding("default", "mock"),
                     provider_binding("default", "codex-local", "selected-model")]:
        with pytest.raises(ValueError, match="REFUSE_INPUT"):
            access.controller().dispatch("test-run", expected_version=run["version"], provider=provider)
    assert controller.inspect("test-run") == run
    config(path, [{**grant, "catalog_sha256": "none", "step_id": "second",
                   "selection": "handoff", "accept_project_handoffs": True}])
    controller.dispatch("test-run", expected_version=run["version"],
                        provider=provider_binding("default", "codex-local", "selected-model"))
    final = fake.turns[-1][0]
    assert "See Design guide.md L31." in final["inputs"].values()
    assert "project_sources" not in final and "catalog" not in final


def test_operator_preparation_cli_never_prints_reference_contents(setup, repo, capsys, monkeypatch):
    root, revision = repo
    args = ["--repo", str(root), "--org", "default", "--revision", revision, "--file", "Design guide.md"]
    assert project.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["revision"] == revision and report["catalog_sha256"]
    assert "Movement example" not in str(report)
    monkeypatch.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
    assert project.main(args) == 1
    assert "catalog_sha256" not in capsys.readouterr().out


def test_existing_runs_need_both_explicit_permission_and_unambiguous_ownership(setup):
    access, controller, _, grant, _, _ = setup
    run = controller.inspect("test-run")
    del run["team_id"]
    assignment = {**grant, "organization_id": "default",
                  "provider": provider_binding("default", "codex-local", "selected-model")}
    assert access.live_read(run, assignment).team_id == "creative"
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        access.live_read({**run, "team_id": None}, assignment)
    _set_teams(access.org, _team("creative"), _team("second"))
    with pytest.raises(ValueError, match="REFUSE_INPUT"):
        access.live_read(run, assignment)
