"""Exercise organization packs against isolated named organizations."""
import hashlib
import json

import pytest
import yaml

from pipeline import authoring, organization_pack
from pipeline.org_context import resolve_org
from pipeline.team_maps import installed_teams


def _call(root, org, action, **payload):
    return organization_pack.handle_pack(root, org, {"action": action, **payload})


def _export(root):
    return _call(root, "source", "export", kind="organization", id="source")["pack"]


def _organization(root, name, *, roles=(), teams=(), **fields):
    folder = root / "orgs" / name
    (folder / "knowledge").mkdir(parents=True)
    (folder / "org.yaml").write_text(yaml.safe_dump({
        "id": name, "name": name, "active_roles": list(roles), "teams": list(teams),
        "default_workflow": None, **fields,
    }), encoding="utf-8")
    return folder


def _card(folder, kind, key, *, body=None, **fields):
    path = folder / "knowledge" / authoring.default_target_relpath(kind, key)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(authoring._render_doc({
        "id": key, "type": kind, "owner": "local", "source": "studio",
        "confidence": 1.0, "effective_from": "2025-01-01", **fields,
    }, body or f"Instructions for {key}."), encoding="utf-8")
    return path


def _team(key, name, workflow, *, derive_roles=False):
    return {
        "id": key, "name": name, "role_ids": ["role-maker"],
        "workflow_ids": [workflow], "derive_roles": derive_roles,
    }


def _local_teams(folder, teams):
    path = folder / "data" / "teams.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump({"teams": teams}), encoding="utf-8")
    return path


def _snapshot(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def project(tmp_path):
    source = _organization(tmp_path, "source", roles=["role-maker", "role-solo", "role-unassigned"],
                           description="Local description", default_workflow="solo-flow")
    destination = _organization(tmp_path, "destination", roles=["role-maker"],
                                description="Destination description", default_workflow="local-flow")
    _local_teams(source, [
        _team("art", "Asset builders", "make-flow"),
        _team("art-imported", "Asset reviewers", "review-flow", derive_roles=True),
    ])
    _card(source, "policy", "policy-shared")
    _card(source, "role", "role-maker", required_ids=["policy-shared"])
    _card(source, "role", "role-solo")
    _card(source, "role", "role-unassigned")
    _card(source, "workflow", "make-flow", steps=["role-maker"])
    _card(source, "workflow", "review-flow", steps=["role-maker"])
    _card(source, "workflow", "solo-flow", steps=["role-solo"], on_complete={"hook": "local"})
    _card(source, "policy", "policy-unassigned")
    return tmp_path, source, destination


def test_organization_round_trip_remaps_shared_graph_and_preserves_team_ids(project):
    root, source, destination = project
    original_team = {
        "id": "art", "name": "Local art team", "role_ids": ["role-maker"], "workflow_ids": [],
    }
    _local_teams(destination, [original_team])
    preserved = [
        _card(destination, "policy", "policy-shared", body="Destination instructions."),
        _card(destination, "role", "role-maker", required_ids=[]),
        _card(destination, "workflow", "make-flow", steps=["role-maker"]),
    ]
    before = {path: path.read_bytes() for path in preserved}
    source_before = _snapshot(source)

    pack = _export(root)
    assert pack["schema_version"] == 3
    assert pack["roots"] == [{"kind": "organization", "id": "source"}]
    assert pack["pack_id"] == "source"
    assert {
        (item["kind"], item["id"]) for item in pack["items"]
    } == {
        ("policy", "policy-shared"), ("policy", "policy-unassigned"),
        ("role", "role-maker"), ("role", "role-solo"), ("role", "role-unassigned"),
        ("workflow", "make-flow"), ("workflow", "review-flow"), ("workflow", "solo-flow"),
        ("team", "art"), ("team", "art-imported"),
    }
    assert len(pack["items"]) == 10
    assert [item["kind"] for item in pack["items"][-2:]] == ["team", "team"]
    content = json.dumps(pack)
    assert "Local description" not in content and "on_complete" not in content

    destination_before = _snapshot(destination)
    preview = _call(root, "destination", "preview", content=content)
    assert _snapshot(destination) == destination_before
    mappings = {(row["kind"], row["id"]): row["target_id"] for row in preview["items"]}
    assert mappings["policy", "policy-shared"] == "policy-shared-imported"
    assert mappings["role", "role-maker"] == "role-maker-imported"
    assert mappings["workflow", "make-flow"] == "make-flow-imported"
    assert mappings["team", "art"] == "art-imported-2"
    assert mappings["team", "art-imported"] == "art-imported"
    _call(root, "destination", "apply", content=content, token=preview["token"])

    dest = resolve_org(root, "destination")
    assert set(dest.manifest.active_roles) == {"role-maker", "role-maker-imported", "role-solo", "role-unassigned"}
    assert dest.manifest.description == "Destination description"
    assert dest.manifest.default_workflow == "local-flow"
    teams, _ = installed_teams(dest.org_root, dest.manifest)
    assert {team.id: team.model_dump(exclude_defaults=True) for team in teams} == {
        "art": original_team,
        "art-imported-2": {
            "id": "art-imported-2", "name": "Asset builders",
            "role_ids": ["role-maker-imported"], "workflow_ids": ["make-flow-imported"],
        },
        "art-imported": {
            "id": "art-imported", "name": "Asset reviewers", "derive_roles": True,
            "role_ids": ["role-maker-imported"], "workflow_ids": ["review-flow"],
        },
    }
    role, _ = authoring._parse_doc((dest.knowledge_dir / "roles" / "role-maker-imported.md").read_text())
    assert role["required_ids"] == ["policy-shared-imported"]
    for workflow_id in ("make-flow-imported", "review-flow"):
        workflow, _ = authoring._parse_doc((dest.knowledge_dir / "workflows" / f"{workflow_id}.md").read_text())
        assert workflow["steps"] == ["role-maker-imported"]
    assert (dest.knowledge_dir / "policy-unassigned.md").is_file()
    assert (dest.knowledge_dir / "workflows" / "solo-flow.md").is_file()
    assert all(path.read_bytes() == previous for path, previous in before.items())
    assert _snapshot(source) == source_before

    repeat = _call(root, "destination", "preview", content=content)
    assert [item["action"] for item in repeat["items"]] == ["reuse"] * 10


def test_organization_filters_local_material_and_keeps_protected_requirements(project):
    root, source, destination = project
    _card(source, "policy", "policy-studio-authorization")
    _card(destination, "policy", "policy-studio-authorization")
    _card(source, "role", "role-solo", required_ids=["policy-studio-authorization"])
    _card(source, "policy", "policy-private", private=True)
    _card(source, "policy", "policy-never-portable", portable=False)
    _card(source, "policy", "policy-excluded")
    _card(source, "role", "role-inactive")
    _card(source, "workflow", "private-flow", steps=["role-maker"], private=True)
    _card(source, "policy", "policy-destructive-ops")
    _card(destination, "policy", "policy-destructive-ops")
    (source / "data" / "pack-exclusions.txt").write_text("policy-excluded\n", encoding="utf-8")
    pack = _export(root)
    assert pack["external_requirements"] == [
        {"kind": "policy", "id": "policy-destructive-ops"},
        {"kind": "policy", "id": "policy-studio-authorization"},
    ]
    assert {item["id"] for item in pack["items"]}.isdisjoint({
        "policy-studio-authorization", "policy-destructive-ops", "policy-private",
        "policy-never-portable", "policy-excluded", "role-inactive", "private-flow",
    })
    content = json.dumps(pack)
    preview = _call(root, "destination", "preview", content=content)
    assert {item["id"] for item in preview["items"]}.isdisjoint({
        "policy-studio-authorization", "policy-destructive-ops",
    })
    assert any("policy-studio-authorization" in warning for warning in preview["warnings"])

    _card(source, "role", "role-solo", required_ids=["policy-private"])
    with pytest.raises(ValueError, match="outside the portable library"):
        _export(root)


@pytest.mark.parametrize("protected_id", ["policy-secrets", "policy-destination-only"])
def test_organization_cannot_install_protected_or_local_only_ids(project, protected_id):
    root, source, destination = project
    _card(source, "policy", "policy-destination-only")
    _card(destination, "policy", "policy-destination-only", private=True)
    pack = _export(root)
    if protected_id == "policy-secrets":
        item = next(row for row in pack["items"] if row["id"] == "policy-destination-only")
        item["id"] = protected_id
        item["markdown"] = item["markdown"].replace("policy-destination-only", protected_id)
        item["sha256"] = hashlib.sha256(item["markdown"].encode()).hexdigest()
        pack["items"] = [item]
    before = _snapshot(destination)
    with pytest.raises(ValueError, match="protected or excluded"):
        _call(root, "destination", "preview", content=json.dumps(pack))
    assert _snapshot(destination) == before


@pytest.mark.parametrize("malformation", ["wrong-root", "multiple-roots", "team-before-doc", "duplicate-team",
                                          "bad-team-digest", "missing-team-workflow"])
def test_malformed_organization_pack_cannot_write(project, malformation):
    root, _, destination = project
    pack = _export(root)
    if malformation == "wrong-root":
        pack["roots"][0]["kind"] = "team"
    elif malformation == "multiple-roots":
        pack["roots"].append({"kind": "organization", "id": "extra"})
    elif malformation == "team-before-doc":
        pack["items"].insert(0, pack["items"].pop())
    elif malformation == "duplicate-team":
        pack["items"].append(pack["items"][-1])
    elif malformation == "bad-team-digest":
        pack["items"][-1]["sha256"] = "0" * 64
    elif malformation == "missing-team-workflow":
        pack["items"] = [row for row in pack["items"] if row["id"] != "review-flow"]
    before = _snapshot(destination)
    with pytest.raises(ValueError):
        _call(root, "destination", "preview", content=json.dumps(pack))
    assert _snapshot(destination) == before


def test_organization_export_is_scoped_to_selected_organization(project):
    root, _, _ = project
    with pytest.raises(ValueError):
        _call(root, "destination", "export", kind="organization", id="source")


def test_large_organization_pack_rolls_back_and_retries(project, monkeypatch):
    root, source, destination = project
    for index in range(70):
        _card(source, "policy", f"policy-number-{index:02}")
    teams_path = _local_teams(destination, [])
    content = json.dumps(_export(root))
    preview = _call(root, "destination", "preview", content=content)
    assert len(preview["items"]) == 80
    before = _snapshot(destination)
    before_teams = teams_path.read_bytes()
    write = authoring._atomic_write_bytes

    def fail_after_replacing_teams(path, data):
        write(path, data)
        if path == teams_path and data != before_teams:
            raise OSError("simulated write failure")

    with monkeypatch.context() as patch:
        patch.setattr(authoring, "_atomic_write_bytes", fail_after_replacing_teams)
        with pytest.raises(ValueError, match="storage"):
            _call(root, "destination", "apply", content=content, token=preview["token"])
    assert before.items() <= _snapshot(destination).items()
    assert not (destination / "knowledge" / "workflows").exists()
    assert _snapshot(destination / "knowledge") == {
        path.relative_to("knowledge"): data for path, data in before.items() if path.parts[0] == "knowledge"
    }
    assert not (destination / "data" / authoring.PACK_JOURNAL).exists()

    _call(root, "destination", "apply", content=content, token=preview["token"])
    assert len(list((destination / "knowledge").glob("policy-number-*.md"))) == 70
    dest = resolve_org(root, "destination")
    teams, _ = installed_teams(dest.org_root, dest.manifest)
    assert {team.id for team in teams} == {"art", "art-imported"}
    repeat = _call(root, "destination", "preview", content=content)
    assert all(item["action"] == "reuse" for item in repeat["items"])


def test_legacy_watchdog_thresholds_transfer_without_exempting_secrets_in_body(project):
    root, source, destination = project
    watchdog = {"role": "role-solo", "cadence_turns": 5, "token_warn": 100000, "token_limit": 150000}
    _card(source, "workflow", "solo-flow", steps=["role-solo"], watchdog=watchdog)
    content = json.dumps(_export(root))
    preview = _call(root, "destination", "preview", content=content)
    _call(root, "destination", "apply", content=content, token=preview["token"])
    path = destination / "knowledge" / "workflows" / "solo-flow.md"
    metadata, _ = authoring._parse_doc(path.read_text(encoding="utf-8"))
    assert metadata["watchdog"] == watchdog

    for assignment in ("token_warn: 100000", "PASSWORD=synthetic-value-123"):
        _card(source, "workflow", "solo-flow", steps=["role-solo"], watchdog=watchdog, body=assignment)
        with pytest.raises(ValueError, match="sensitive text"):
            _export(root)


def test_legacy_watchdog_does_not_exempt_multiline_output_contract(project):
    root, source, _ = project
    watchdog = {"role": "role-solo", "cadence_turns": 5, "token_warn": 100000, "token_limit": 150000}
    _card(source, "workflow", "solo-flow", steps=["role-solo"], watchdog=watchdog,
          output_contract="one\ntoken_limit: 123456\ntwo")
    with pytest.raises(ValueError, match="sensitive text"):
        _export(root)


def test_organization_pack_limit_counts_actual_utf8_bytes(project, monkeypatch):
    root, source, _ = project
    _card(source, "policy", "policy-unassigned", body="Review the café artwork.")
    pack = _export(root)
    compact = json.dumps(pack, ensure_ascii=False, separators=(",", ":"))
    byte_limit = len(compact.encode("utf-8"))
    monkeypatch.setattr(organization_pack, "_ORG_LIMIT", byte_limit)

    assert _export(root) == pack
    preview = _call(root, "destination", "preview", content=compact)
    assert len(preview["items"]) == len(pack["items"])
    with pytest.raises(ValueError, match="too large"):
        _call(root, "destination", "preview", content=compact + "\n")


def test_organization_preview_rejects_team_directory_overflow(project, monkeypatch):
    root, _, destination = project
    content = json.dumps(_export(root))
    before = _snapshot(destination)
    monkeypatch.setattr(organization_pack, "TEAM_DIRECTORY_LIMIT", 1)
    with pytest.raises(ValueError, match="team directory size limit"):
        _call(root, "destination", "preview", content=content)
    assert _snapshot(destination) == before
