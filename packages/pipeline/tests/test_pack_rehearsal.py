"""Move one studio between two separate installations with different owners and local edits."""

import json
from pathlib import Path
import shutil

import pytest
import yaml

from pipeline import authoring, organization_pack, pack_rehearsal
from pipeline.org_context import resolve_org
from pipeline.organization_pack import handle_pack
from pipeline.team_maps import installed_teams
from pipeline.workflow_controller import WorkflowController

ROOT = Path(__file__).resolve().parents[3]
STUDIO = ROOT / "templates" / "game-dev-studio" / "knowledge"
PRIVATE = ("policy-private-example", "Unreleased character notes", "run-7f3a", "synthetic-credential-value",
           "local-only-log", "owner@example.invalid")
STEP = {"required_checks": ["artifact-nonempty"], "attempt_limit": 2, "exclusive_paths": []}
CRATE_FLOW = {
    "schema_version": 2,
    "steps": [
        {"step_id": "model", "role_id": "role-ui-effects-artist", "output_contract": "mesh",
         "required_policy_ids": ["policy-scale"], **STEP, "exclusive_paths": ["art/crate/"]},
        {"step_id": "check", "role_id": "role-qa-tester", "output_contract": "report",
         "required_policy_ids": ["policy-scale"], **STEP},
    ],
    "communication": {"default": "deny", "edges": [
        {"from_step_id": "check", "to_step_id": "model", "kinds": ["question"], "max_rounds": 1, "max_body_bytes": 256}]},
    "budgets": {"max_corrective_retries_per_edge": 1, "max_rejection_events": 2, "max_transport_retries": 1},
    "completion": {"hook_id": "none", "require_all_steps_accepted": True},
}


def card(knowledge, kind, key, body, **fields):
    path = knowledge / authoring.default_target_relpath(kind, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(authoring._render_doc({
        "id": key, "type": kind, "owner": "owner@example.invalid", "source": "internal", "confidence": 1.0,
        "effective_from": "2025-01-01", **json.loads(json.dumps(fields))}, body), encoding="utf-8")
    return path


def installation(root, org_id, roles=(), teams=()):
    shutil.copytree(ROOT / "shared" / "policies", root / "shared" / "policies")
    shutil.copytree(STUDIO, root / "templates" / "game-dev-studio" / "knowledge")
    folder = root / "orgs" / org_id
    (folder / "knowledge").mkdir(parents=True)
    (folder / "data").mkdir()
    (folder / "org.yaml").write_text(yaml.safe_dump({
        "id": org_id, "name": f"{org_id} studio", "owner": f"{org_id}-owner", "active_roles": list(roles),
        "teams": list(teams), "default_workflow": None}), encoding="utf-8")
    return folder


def files(root):
    """Read everything except empty lock files, which any write attempt may leave."""
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and path.name != ".authoring.lock" and ".team-setup" not in path.parts}


@pytest.fixture
def sender(tmp_path):
    root = tmp_path / "sender"
    roles = sorted(path.stem for path in (STUDIO / "roles").glob("*.md"))
    folder = installation(root, "north", roles, [{
        "id": "props", "name": "Prop team", "derive_roles": True, "role_ids": [], "workflow_ids": ["crate-art"]}])
    shutil.copytree(STUDIO, folder / "knowledge", dirs_exist_ok=True)
    card(folder / "knowledge", "policy", "policy-scale", "Use one unit per metre.", tags=["presentation"])
    card(folder / "knowledge", "workflow", "crate-art", "Prepare a synthetic crate.", **CRATE_FLOW)
    # Material that belongs to this owner and must never travel.
    card(folder / "knowledge", "policy", "policy-private-example", "Unreleased character notes.", private=True)
    proposal = folder / "knowledge" / "proposals" / "draft"
    proposal.mkdir(parents=True)
    (proposal / "artifact.md").write_text("Unreleased character notes", encoding="utf-8")
    (folder / "data" / "role-runs.jsonl").write_text('{"run": "run-7f3a"}\n', encoding="utf-8")
    (folder / "data" / "session.log").write_text("local-only-log", encoding="utf-8")
    (folder / "data" / "credentials.json").write_text('{"value": "synthetic-credential-value"}', encoding="utf-8")
    return root


@pytest.fixture
def recipient(tmp_path):
    root = tmp_path / "recipient"
    folder = installation(root, "south", ["role-qa-tester"], [
        {"id": "props", "name": "Local props", "role_ids": ["role-qa-tester"], "workflow_ids": []}])
    card(folder / "knowledge", "policy", "policy-scale", "Use one unit per centimetre.", tags=["presentation"])
    card(folder / "knowledge", "role", "role-qa-tester", "Test with the local checklist.",
         required_ids=["policy-scale"], allowed_tags=[])
    (folder / "data" / "pack-exclusions.txt").write_text("policy-south-only\n", encoding="utf-8")
    return root


def exported(root):
    return json.dumps(handle_pack(root, "north", {"action": "export", "kind": "organization", "id": "north"})["pack"])


def preview(root, content):
    return handle_pack(root, "south", {"action": "preview", "content": content})


def apply(root, content, token):
    return handle_pack(root, "south", {"action": "apply", "content": content, "token": token, "confirm_paths": True})


def test_two_owners_transfer_a_studio_and_compare_behavior(sender, recipient):
    source, local = files(sender), files(recipient)
    content = exported(sender)
    for private in (*PRIVATE, str(sender), "north studio", "north-owner"):
        assert private not in content

    # Preview, then cancel. A cancelled import is a preview nobody approved.
    review = preview(recipient, content)
    assert files(recipient) == local
    targets = {(row["kind"], row["id"]): (row["action"], row["target_id"]) for row in review["items"]}
    assert targets["policy", "policy-scale"] == ("rename", "policy-scale-imported")
    assert targets["role", "role-qa-tester"] == ("rename", "role-qa-tester-imported")
    assert targets["team", "props"] == ("rename", "props-imported")
    assert review["path_scopes"] == ["crate-art / model / role-ui-effects-artist → art/crate/"]
    before = pack_rehearsal.record(recipient, "south", content)
    assert "workflow:crate-art" in before["not_installed"]
    with pytest.raises(ValueError, match="approve destination path"):
        handle_pack(recipient, "south", {"action": "apply", "content": content, "token": review["token"]})
    assert files(recipient) == local
    # An approval given on one installation is worthless on the other.
    foreign = handle_pack(sender, "north", {"action": "preview", "content": content})["token"]
    with pytest.raises(ValueError, match="stale"):
        apply(recipient, content, foreign)

    apply(recipient, content, review["token"])
    after = files(recipient)
    unchanged = {path for path in local if not path.endswith("org.yaml")}
    assert all(after[path] == local[path] for path in unchanged)
    south = resolve_org(recipient, "south")
    assert (south.manifest.name, south.manifest.owner) == ("south studio", "south-owner")
    assert south.manifest.active_roles[0] == "role-qa-tester"
    teams = {team.id: team for team in installed_teams(south.org_root, south.manifest)[0]}
    assert (teams["props"].name, teams["props"].role_ids) == ("Local props", ["role-qa-tester"])
    assert teams["props-imported"].role_ids == ["role-ui-effects-artist", "role-qa-tester-imported"]

    ours = pack_rehearsal.record(sender, "north", content)
    theirs = pack_rehearsal.record(recipient, "south", content)
    result = pack_rehearsal.compare(ours, theirs)
    assert result["matches"] is False
    # The recipient's own scale policy shares a tag with the imported artist, so the comparison names that role.
    assert result["differences"] == {"role:role-ui-effects-artist": ["local_guidance"]}
    assert not result["not_ready"] and not result["not_installed"]
    assert result["renamed"] == ["policy:policy-scale", "role:role-qa-tester", "team:props"]
    assert "south" not in json.dumps(theirs) and "centimetre" not in json.dumps(theirs)
    assert str(recipient) not in json.dumps(theirs)

    # A dry run resolves the same steps, permissions and messages. It starts nothing.
    flows = [
        WorkflowController(organization_id=org, repository=root, knowledge_dir=root / "orgs" / org / "knowledge",
                           data_dir=root / "orgs" / org / "data").preview("Prepare a crate", "crate-art")["workflow"]
        for root, org in ((sender, "north"), (recipient, "south"))
    ]
    renamed = {"policy-scale-imported": "policy-scale", "role-qa-tester-imported": "role-qa-tester"}
    for step in flows[1]["steps"]:
        step["role_id"] = renamed.get(step["role_id"], step["role_id"])
        step["required_policy_ids"] = [renamed.get(key, key) for key in step["required_policy_ids"]]
    assert all(flows[0][key] == flows[1][key] for key in ("steps", "communication", "budgets", "completion"))
    assert files(sender) == source


def test_incompatible_or_unsafe_packs_leave_both_installations_unchanged(sender, recipient):
    content = exported(sender)
    source, local = files(sender), files(recipient)
    newer = json.dumps({**json.loads(content), "schema_version": 4})
    with pytest.raises(ValueError, match="Unsupported pack schema version"):
        preview(recipient, newer)
    # A recipient pin this installation does not hold cannot be satisfied by the sender.
    manifest = recipient / "orgs" / "south" / "org.yaml"
    pinned = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    pinned["shared_policies"] = [{"id": "policy-secrets", "version": "9.0.0", "mode": "mandatory"}]
    manifest.write_text(yaml.safe_dump(pinned), encoding="utf-8")
    with pytest.raises(ValueError, match="policy-secrets"):
        preview(recipient, content)
    manifest.write_bytes(local["orgs/south/org.yaml"])
    # The recipient keeps an ID local, so a sender cannot install over it.
    (recipient / "orgs/south/data/pack-exclusions.txt").write_text("crate-art\n", encoding="utf-8")
    with pytest.raises(ValueError, match="protected or excluded"):
        preview(recipient, content)
    (recipient / "orgs/south/data/pack-exclusions.txt").write_bytes(local["orgs/south/data/pack-exclusions.txt"])
    assert (files(sender), files(recipient)) == (source, local)

    card(sender / "orgs/north/knowledge", "policy", "policy-scale", "Read C:\\studio\\scale.txt first.")
    with pytest.raises(ValueError, match="sensitive text or a machine path"):
        exported(sender)


def test_failed_import_rolls_back_to_the_recipients_customizations(sender, recipient, monkeypatch):
    content = exported(sender)
    local = files(recipient)
    token = preview(recipient, content)["token"]
    write, seen = authoring._atomic_write_bytes, []

    def fail_at_teams(path, data):
        seen.append(path.name)
        if path.name == "teams.yaml":
            raise OSError("synthetic write failure")
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(authoring, "_atomic_write_bytes", fail_at_teams)
        with pytest.raises(ValueError, match="storage"):
            apply(recipient, content, token)
    assert "org.yaml" in seen
    assert files(recipient) == local
    assert not (recipient / "orgs/south/data" / organization_pack._JOURNAL).exists()
    # The same reviewed pack still applies after the failure.
    apply(recipient, content, preview(recipient, content)["token"])
    assert not pack_rehearsal.record(recipient, "south", content)["not_installed"]


def test_comparison_reports_missing_and_changed_items(sender, recipient, tmp_path, capsys, monkeypatch):
    content = exported(sender)
    ours = pack_rehearsal.record(sender, "north", content)
    assert pack_rehearsal.compare(ours, ours)["matches"]
    missing = pack_rehearsal.compare(ours, pack_rehearsal.record(recipient, "south", content))
    assert missing["differences"]["workflow:crate-art"] == ["not installed"]
    hidden = json.loads(json.dumps(ours))
    next(row for row in hidden["items"] if row["id"] == "role-producer")["behavior"]["local_guidance"] = 1
    # One local policy on each side is not a match. They can be different policies.
    assert pack_rehearsal.compare(hidden, hidden)["differences"] == {"role:role-producer": ["local_guidance"]}
    altered = json.loads(json.dumps(ours))
    flow = next(row for row in altered["items"] if row["id"] == "crate-art")
    flow["behavior"]["steps"][1]["checks"] = []
    assert pack_rehearsal.compare(ours, altered)["differences"] == {"workflow:crate-art": ["steps"]}
    with pytest.raises(ValueError, match="different packs"):
        pack_rehearsal.compare(ours, {**ours, "pack_sha256": "0" * 64})
    with pytest.raises(ValueError, match="two complete records"):
        pack_rehearsal.compare(ours, {"version": 1})

    monkeypatch.setattr(pack_rehearsal, "find_code_root", lambda: sender)
    pack, saved = tmp_path / "studio.json", tmp_path / "north.json"
    pack.write_text(content, encoding="utf-8")
    assert pack_rehearsal.main(["record", "--org", "north", "--pack", str(pack)]) == 0
    saved.write_text(capsys.readouterr().out, encoding="utf-16")  # As Windows PowerShell saves it.
    assert pack_rehearsal.main(["compare", "--sender", str(saved), "--recipient", str(saved)]) == 0
    assert json.loads(capsys.readouterr().out)["matches"]
    assert pack_rehearsal.main(["record", "--org", "north", "--pack", str(tmp_path / "none.json")]) == 1


def test_repeated_steps_empty_teams_and_local_hooks(sender, recipient):
    knowledge = sender / "orgs/north/knowledge"
    card(knowledge, "workflow", "double-check", "Test twice.",
         steps=["role-qa-tester", "role-reviewer", "role-qa-tester"], on_complete={"hook": "north-only"})
    manifest = sender / "orgs/north/org.yaml"
    raw = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    raw["teams"].append({"id": "future", "name": "Future team", "role_ids": [], "workflow_ids": []})
    manifest.write_text(yaml.safe_dump(raw), encoding="utf-8")
    content = exported(sender)
    apply(recipient, content, preview(recipient, content)["token"])
    ours = pack_rehearsal.record(sender, "north", content)
    theirs = pack_rehearsal.record(recipient, "south", content)
    result = pack_rehearsal.compare(ours, theirs)
    assert result["differences"]["workflow:double-check"] == ["local_hook"]
    assert "team:future" not in result["differences"] and not result["not_ready"]
    assert "role-qa-tester-imported" not in json.dumps(theirs) and "north-only" not in json.dumps(ours)
