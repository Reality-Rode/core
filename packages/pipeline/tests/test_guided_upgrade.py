"""Existing guided teams retain their session route when a managed map is added."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline import authoring, workflow_access
from pipeline.org_context import resolve_org
from pipeline.team_directories import ensure_project_team, match_team
from pipeline.team_maps import build_team_map, local_team_directory
from pipeline.team_setup import SetupError, create_guided_project, upgrade_guided_project
from pipeline.workflow_controller import STORE_FILENAME, WorkflowController, provider_binding
from pipeline.workflow_draft import validate_candidate
from pipeline.workflow_spec import WorkflowContractError
from pipeline.workflow_store import WorkflowStore


ROOT = Path(__file__).resolve().parents[3]
PREVIEW = {"team_id": "garden", "action": "preview"}
SESSION = "workflow-planting"
MANAGED = SESSION + "-v2"
STEPS = ["role-planner", "role-grower"]
PINS = ["policy-destructive-ops", "policy-secrets"]


@pytest.fixture
def garden(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    org = root / "orgs/garden"
    knowledge = org / "knowledge"
    project = tmp_path / "garden"
    project.mkdir()
    (org / "data").mkdir(parents=True)
    (knowledge / "roles").mkdir(parents=True)
    (knowledge / "workflows").mkdir()
    shutil.copytree(ROOT / "shared", root / "shared")
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    for pid in PINS:
        shutil.copyfile(root / "shared/policies" / pid / "1.0.0.md", knowledge / f"{pid}.md")
    manifest = {
        "schema_version": 1, "name": "Garden", "id": "garden", "owner": "local", "description": "",
        "created_at": "2026-01-01T00:00:00+00:00", "status": "active", "target_repo": {"path": str(project)},
        "active_roles": STEPS, "default_workflow": SESSION,
        "shared_policies": [{"id": p, "mode": "mandatory", "version": "1.0.0"} for p in PINS],
    }
    (org / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    team = {"id": "garden", "name": "Gardening", "role_ids": STEPS, "workflow_ids": [SESSION], "derive_roles": True}
    (org / "data/teams.yaml").write_text(yaml.safe_dump({"teams": [team]}), encoding="utf-8")

    def write(kind, key, name, body, **fields):
        file = knowledge / authoring.default_target_relpath(kind, key)
        fm = {"id": key, "name": name, "type": kind, "source": "guided-setup", "owner": "local",
              "organization_id": "garden", "confidence": 1.0, "effective_from": "2026-01-01", **fields}
        file.write_text(authoring._render_doc(fm, body), encoding="utf-8")

    write("workflow", SESSION, "Garden delivery", "# Garden delivery", steps=STEPS)
    write("policy", "policy-soil-test", "Soil test", "Measure soil acidity before planting.")
    write("role", STEPS[0], "Planner", "# Planner\n\nPlan the beds.", required_ids=PINS,
          output_contract="Planting plan", routing_keywords=["Planner"], tags=["planning"], allowed_tags=[])
    write("role", STEPS[1], "Grower", "# Grower\n\nPlant the beds.",
          required_ids=[*PINS, "policy-soil-test"], output_contract="Planting log", forbidden=["change-site"])
    return root, resolve_org(root, "garden")


def snapshot(org):
    return {path: path.read_bytes() for path in [org.org_root / "org.yaml", org.data_dir / "teams.yaml",
                                               *org.knowledge_dir.rglob("*.md")]}


def apply(root, review, **kw):
    return upgrade_guided_project(root, "garden", {**PREVIEW, "action": "apply", "version": review["version"], **kw})


def test_upgrade_is_reviewed_preserves_project_and_is_repeat_safe(garden):
    root, org = garden
    original_route = ensure_project_team(root, org.org_id, org.target_repo_root)
    before = snapshot(org)
    review = upgrade_guided_project(root, "garden", PREVIEW)
    assert review["status"] == "available" and review["managed_id"] == MANAGED
    assert snapshot(org) == before
    assert review["plan"]["roles"][0]["tags"] == ["planning"]
    assert review["plan"]["roles"][0]["allowed_tags"] == []
    assert review["plan"]["roles"][1]["allowed_tags"] == ["soil-test"]
    assert review["plan"]["policies"][0]["tags"] == ["soil-test"]
    assert apply(root, review) == {"ok": True, "status": "upgraded", "managed_id": MANAGED}
    after = snapshot(org)
    assert org.manifest.default_workflow == SESSION
    for path, original in before.items():
        if path.name in {"org.yaml", *(f"{pid}.md" for pid in PINS)}:
            assert after[path] == original
        if path.suffix == ".md":
            old, body = authoring._parse_doc(original.decode().replace("\r\n", "\n"))
            new, new_body = authoring._parse_doc(after[path].decode().replace("\r\n", "\n"))
            assert new.items() >= old.items() and body == new_body and new["tags"]
    assert local_team_directory(org.org_root).teams[0].workflow_ids == [SESSION, MANAGED]
    assert match_team(root, org.target_repo_root) == original_route
    assert original_route.workflow_ids == (SESSION,)
    flows = {f["id"]: f for f in build_team_map(org.knowledge_dir, organization_id="garden")["workflows"]}
    assert flows[SESSION]["source"] == flows[MANAGED]["source"] == "guided-setup"
    assert flows[SESSION]["communication"] is None
    raw, _ = authoring._parse_doc((org.knowledge_dir / f"workflows/{MANAGED}.md").read_text(encoding="utf-8"))
    spec = validate_candidate(org.knowledge_dir, raw)
    assert [step["role_id"] for step in spec["steps"]] == STEPS
    assert spec["steps"][1]["required_policy_ids"] == [*PINS, "policy-soil-test"]
    assert spec["communication"] == {"default": "deny", "edges": [
        {**edge, "max_rounds": 2, "max_body_bytes": 4096} for edge in review["plan"]["workflow"]["channels"]
    ]}
    assert len(flows[MANAGED]["communication"]) == 2
    assert upgrade_guided_project(root, "garden", PREVIEW)["status"] == "current"
    with pytest.raises(SetupError):
        apply(root, review)
    assert snapshot(org) == after


def test_upgraded_channels_enforce_direction_and_replies(garden):
    root, org = garden
    apply(root, upgrade_guided_project(root, "garden", PREVIEW))
    controller = WorkflowController(
        organization_id=org.org_id, repository=org.target_repo_root, knowledge_dir=org.knowledge_dir,
        data_dir=org.data_dir, team_resolver=workflow_access.WorkflowAccess(org).resolve_team,
    )
    run_id = "garden-test"
    binding = provider_binding("garden", "mock")
    controller.start(run_id, "Plan the garden", MANAGED, team_id="garden")
    planner = controller.dispatch(
        run_id, expected_version=controller.inspect(run_id)["version"], provider=binding,
    )["assignment"]
    grower = controller.assign_peer(
        run_id, expected_version=controller.inspect(run_id)["version"], step_id=STEPS[1], provider=binding,
    )
    assert grower["allowed_actions"] == ["message"]

    def send(sender, receiver, kind, message_id):
        now = datetime.now(UTC)
        controller.message(
            run_id, assignment_id=sender["assignment_id"], session_id=sender["session_id"],
            recipient_step_id=receiver["step_id"],
            message={"message_id": message_id, "correlation_id": "plot" if kind != "feedback" else "notes",
                     "kind": kind, "body": "Plot dimensions", "created_at": now.isoformat(),
                     "expires_at": (now + timedelta(minutes=2)).isoformat()},
        )

    with pytest.raises(WorkflowContractError, match="REFUSE_CHANNEL"):
        send(planner, grower, "question", "wrong-way")
    with pytest.raises(WorkflowContractError, match="live reverse question"):
        send(planner, grower, "answer", "no-question")
    send(grower, planner, "question", "ask")
    send(planner, grower, "answer", "reply")
    send(grower, planner, "feedback", "comment")
    run = controller.inspect(run_id)
    assert [item["kind"] for item in run["messages"]] == ["question", "answer", "feedback"]
    assert run["active_step_id"] == STEPS[0]


def test_local_customizations_are_version_bound(garden):
    root, org = garden
    settings = {"tags": {STEPS[1]: ["horticulture"], "policy-soil-test": ["soil"]},
                "allowed_tags": {STEPS[1]: ["soil"]},
                "channels": [{"from_step_id": STEPS[1], "to_step_id": STEPS[0], "kinds": ["feedback"]}]}
    review = upgrade_guided_project(root, "garden", {**PREVIEW, "settings": settings})
    assert review["plan"]["roles"][1]["tags"] == ["horticulture"]
    before = snapshot(org)
    with pytest.raises(SetupError, match="Preview"):
        apply(root, review)
    assert snapshot(org) == before
    apply(root, review, settings=settings)
    managed, = [f for f in build_team_map(org.knowledge_dir, organization_id="garden")["workflows"]
                if f["id"] == MANAGED]
    assert [(e["from"], e["to"], e["kinds"]) for e in managed["communication"]] == [(STEPS[1], STEPS[0], ["feedback"])]


@pytest.mark.parametrize("opening", [b"---", b"--- "])
def test_keep_comments_newlines_and_local_body(garden, opening):
    root, org = garden
    path = org.knowledge_dir / "roles/role-grower.md"
    raw = path.read_bytes().replace(b"\r\n", b"\n").replace(b"name: Grower", b"name: Grower  # local note")
    raw = opening + raw[3:].replace(b"owner: local", b"owner: 'local'\ntags: []  # owner comment")
    raw = (raw + b"\n## Additional instructions\n\nLocal, verified edits.  \n\n").replace(b"\n", b"\r\n")
    path.write_bytes(raw)
    review = upgrade_guided_project(root, "garden", PREVIEW)
    apply(root, review)
    header, body = path.read_bytes().split(b"\r\n---\r\n", 1)
    assert header.startswith(opening + b"\r\n")
    assert b"# local note" in header and b"allowed_tags:" in header
    assert b"owner: 'local'\r\ntags: [grower]  # owner comment" in header
    assert body == raw.split(b"\r\n---\r\n", 1)[1]
    assert b"\n" not in header.replace(b"\r\n", b"")


def test_dedicated_chat_runtime_cannot_publish_or_preview(garden, monkeypatch):
    root, org = garden
    review = upgrade_guided_project(root, "garden", PREVIEW)
    before = snapshot(org)
    prefix = workflow_access._profile_directory() / "project-runtimes" / "sample"
    monkeypatch.setattr(authoring.sys, "prefix", str(prefix))
    with pytest.raises(ValueError, match="Studio host"):
        create_guided_project(root, "default", {})
    with pytest.raises(SetupError):
        upgrade_guided_project(root, "garden", PREVIEW)
    with pytest.raises(SetupError):
        apply(root, review)
    assert snapshot(org) == before


@pytest.mark.parametrize("affected", ["role", "step-policy", "attached-policy"])
def test_upgrade_preserves_inflight_runs(garden, affected):
    root, org = garden
    peer = "role-specialist"
    if affected == "attached-policy":
        original = (org.knowledge_dir / "roles/role-grower.md").read_bytes()
        (org.knowledge_dir / f"roles/{peer}.md").write_bytes(original.replace(b"role-grower", peer.encode()))
    review = upgrade_guided_project(root, "garden", PREVIEW)
    before = snapshot(org)
    step = {"role_id": STEPS[1] if affected == "role" else peer,
            "required_policy_ids": ["policy-soil-test"] if affected == "step-policy" else []}
    run = {"status": "paused", "workflow_id": "independent", "spec": {"steps": [step]}}
    store = WorkflowStore(org.data_dir / STORE_FILENAME)
    with store.transaction() as db:
        db.execute("INSERT INTO runs VALUES ('active','garden',?)", (json.dumps(run),))
    with pytest.raises(SetupError, match="Finish the managed run"):
        apply(root, review)
    assert snapshot(org) == before
    with store.transaction() as db:
        db.execute("UPDATE runs SET state=?", (json.dumps({**run, "status": "completed"}),))
        unrelated = {**run, "spec": {"steps": [{"role_id": "role-unrelated"}]}}
        db.execute("INSERT INTO runs VALUES ('unrelated','garden',?)", (json.dumps(unrelated),))
    assert apply(root, review)["status"] == "upgraded"


@pytest.mark.parametrize("change", ["role", "team", "mandatory", "collision", "hardlink"])
def test_stale_or_conflicting_upgrade_never_overwrites(garden, change):
    root, org = garden
    review = upgrade_guided_project(root, "garden", PREVIEW)
    role = org.knowledge_dir / "roles/role-grower.md"
    if change == "team":
        path = org.data_dir / "teams.yaml"
        path.write_bytes(path.read_bytes() + b"\n")
    elif change == "collision":
        (org.knowledge_dir / f"workflows/{MANAGED}.md").write_bytes(b"Unrelated draft")
    elif change == "mandatory":
        path = org.knowledge_dir / "policy-secrets.md"
        path.write_bytes(path.read_bytes() + b"\n")
    elif change == "hardlink":
        (root / "other.md").hardlink_to(role)
    else:
        role.write_bytes(role.read_bytes() + b"\nLater edit\n")
    before = snapshot(org)
    with pytest.raises(SetupError):
        apply(root, review)
    assert snapshot(org) == before


@pytest.mark.parametrize("request_fields", [
    {"team_id": "other"}, {"action": "apply"}, {"name": "override"},
    {"settings": {"tags": {"policy-secrets": ["replaced"]}}},
    {"settings": {"instructions": "Override"}},
    {"settings": {"channels": [{"from_step_id": STEPS[0], "to_step_id": "role-unknown", "kinds": ["answer"]}]}},
])
def test_scope_and_reference_refusals(garden, request_fields):
    root, org = garden
    before = snapshot(org)
    with pytest.raises(SetupError):
        upgrade_guided_project(root, "default", PREVIEW)
    with pytest.raises(SetupError):
        upgrade_guided_project(root, "garden", {**PREVIEW, **request_fields})
    assert snapshot(org) == before


def test_publication_rolls_back_when_membership_write_fails(garden, monkeypatch):
    root, org = garden
    before = snapshot(org)
    review = upgrade_guided_project(root, "garden", PREVIEW)
    write = authoring._atomic_write_bytes

    def simulate_disk_error(path, data):
        if path == org.data_dir / "teams.yaml":
            raise OSError("disk full")
        write(path, data)

    monkeypatch.setattr(authoring, "_atomic_write_bytes", simulate_disk_error)
    with pytest.raises(OSError, match="disk full"):
        apply(root, review)
    assert snapshot(org) == before


def test_upgrade_does_not_grant_optional_access_from_catalog_tags(garden):
    root, org = garden
    policy = org.knowledge_dir / "policy-soil-test.md"
    fm, body = authoring._parse_doc(policy.read_text(encoding="utf-8"))
    fm.update(tags=["horticulture"], injection_tags=[])
    policy.write_text(authoring._render_doc(fm, body), encoding="utf-8")
    plan = upgrade_guided_project(root, "garden", PREVIEW)["plan"]
    assert plan["policies"][0]["tags"] == ["horticulture"]
    assert plan["roles"][1]["allowed_tags"] == []
