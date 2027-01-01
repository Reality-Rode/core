import hashlib
import json

import pytest
import yaml

from pipeline import authoring, organization_pack as packs
from pipeline.injector import _parse_frontmatter


def write(knowledge, key, kind="policy", body="Keep the wording clear.", **fields):
    path = knowledge / authoring.default_target_relpath(kind, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"id": key, "type": kind, "source": "studio", "owner": "private@example.invalid",
            "confidence": 1.0, "effective_from": "2025-01-01", **fields}
    path.write_text(authoring._render_doc(meta, body), encoding="utf-8")
    return path


def org(root, org_id, active_roles=(), **fields):
    path = root / "orgs" / org_id
    knowledge = path / "knowledge"
    knowledge.mkdir(parents=True)
    manifest = {"id": org_id, "name": org_id, "active_roles": list(active_roles), **fields}
    (path / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return knowledge


def request(root, org_id, action, **fields):
    return packs.handle_pack(root, org_id, {"action": action, **fields})


def snapshot(path):
    return {entry.relative_to(path).as_posix(): entry.read_bytes()
            for entry in path.rglob("*") if entry.is_file()}


@pytest.fixture
def repo(tmp_path):
    source = org(tmp_path, "source", ["role-artist"])
    write(source, "policy-first")
    write(source, "policy-second", required_ids=["policy-first"])
    write(source, "policy-secrets", body="Do not store API keys.")
    write(source, "role-artist", "role", "Use meters and put the pivot at the base. See policy-first.",
          required_ids=["policy-second", "policy-first", "policy-secrets"], allowed_tags=["art"],
          forbidden=["publish"], model_hints={"openai": "openai/example#medium"},
          provider_preferences=[{"use": ["xai"], "reason": "Test", "decided": "2026-12-31"}],
          output_contract="Editable model and source files", routing_exclusions=["code review"])
    write(source, "policy-optional", tags=["art"])
    write(source / "proposals", "policy-pending")
    dest = org(tmp_path, "dest", shared_policies=[{"id": "policy-secrets", "mode": "mandatory", "version": "1.0.0"}])
    local_policy = write(dest, "policy-secrets", body="Review local secret handling.")
    pin = tmp_path / "shared" / "policies" / "policy-secrets" / "1.0.0.md"
    pin.parent.mkdir(parents=True)
    pin.write_bytes(local_policy.read_bytes())
    return tmp_path, source, dest


def exported(root):
    return request(root, "source", "export", kind="role", id="role-artist")


def test_artist_round_trip_and_conflict_reuse(repo):
    root, source, dest = repo
    write(dest, "policy-first", body="This team uses another local rule.")
    source_before = snapshot(source.parent)
    dest_before = snapshot(dest.parent)
    result = exported(root)
    pack = result["pack"]
    assert [item["id"] for item in pack["items"]] == ["policy-first", "policy-second", "role-artist"]
    assert pack["external_requirements"] == [{"kind": "policy", "id": "policy-secrets"}]
    content = json.dumps(pack, indent=2)
    assert "private@example.invalid" not in content
    assert "policy-optional" not in content and "policy-pending" not in content
    preview = request(root, "dest", "preview", content=content)
    assert snapshot(dest.parent) == dest_before
    assert [item["action"] for item in preview["items"]] == ["rename", "create", "create"]
    assert "policy-first-imported" in preview["items"][1]["markdown"]
    assert "policy-first-imported" in preview["items"][2]["markdown"]
    assert any("mention of policy-first" in warning for warning in preview["warnings"])
    assert request(root, "dest", "apply", content=content, token=preview["token"]) == preview
    manifest = yaml.safe_load((dest.parent / "org.yaml").read_text(encoding="utf-8"))
    assert manifest["active_roles"] == ["role-artist"]
    assert "provider_preferences" in next(dest.rglob("role-artist.md")).read_text(encoding="utf-8")
    assert "teams" not in manifest
    assert "This team uses another local rule." in (dest / "policy-first.md").read_text(encoding="utf-8")
    assert snapshot(source.parent) == source_before
    again = request(root, "dest", "preview", content=content)
    assert [item["action"] for item in again["items"]] == ["reuse"] * 3
    before_again = snapshot(dest.parent)
    request(root, "dest", "apply", content=content, token=again["token"])
    assert snapshot(dest.parent) == before_again


def test_same_org_reuse_and_stale_destination_or_content(repo):
    root, _, dest = repo
    content = json.dumps(exported(root)["pack"])
    origin = request(root, "source", "preview", content=content)
    assert [item["action"] for item in origin["items"]] == ["reuse"] * 3
    with pytest.raises(ValueError, match="stale"):
        request(root, "dest", "apply", content=content, token=origin["token"])
    preview = request(root, "dest", "preview", content=content)
    with pytest.raises(ValueError, match="stale"):
        request(root, "dest", "apply", content=content + "\n", token=preview["token"])
    write(dest, "policy-added")
    with pytest.raises(ValueError, match="stale"):
        request(root, "dest", "apply", content=content, token=preview["token"])
    assert not (dest / "policy-first.md").exists()


def test_missing_inactive_cyclic_and_unsupported_policy(repo):
    root, source, _ = repo
    write(source, "policy-second", required_ids=["policy-missing"])
    with pytest.raises(ValueError, match="policy-missing"):
        exported(root)
    write(source, "policy-second", required_ids=["policy-first"])
    write(source, "policy-first", required_ids=["policy-second"])
    with pytest.raises(ValueError, match="Cyclic"):
        exported(root)
    write(source, "policy-first", effective_from="2099-01-01")
    with pytest.raises(ValueError, match="policy-first"):
        exported(root)
    write(source, "policy-first", "role")
    with pytest.raises(ValueError, match="policy-first"):
        exported(root)


def test_rejects_protected_tampered_and_secret_packs(repo):
    root, source, dest = repo
    with pytest.raises(ValueError, match="Protected"):
        request(root, "source", "export", kind="policy", id="policy-secrets")
    pack = exported(root)["pack"]
    item = pack["items"][0]
    item["markdown"] = item["markdown"].replace("policy-first", "policy-secrets")
    item["id"] = "policy-secrets"
    with pytest.raises(ValueError):
        request(root, "dest", "preview", content=json.dumps(pack))
    pack = exported(root)["pack"]
    pack["items"][0]["markdown"] += "Sourced elsewhere."
    with pytest.raises(ValueError, match="digest"):
        request(root, "dest", "preview", content=json.dumps(pack))
    pack["items"][0]["markdown"] += "\nAPI_KEY=synthetic-credential-value\n"
    pack["items"][0]["sha256"] = hashlib.sha256(pack["items"][0]["markdown"].encode()).hexdigest()
    with pytest.raises(ValueError, match="sensitive"):
        request(root, "dest", "preview", content=json.dumps(pack))
    write(source, "policy-first", body=r"Edit C:\Private\Art\crate.blend.")
    with pytest.raises(ValueError, match="machine path"):
        exported(root)
    assert not (dest / "policy-first.md").exists()


@pytest.mark.parametrize("content", [
    '{"schema_version":1,"schema_version":2}',
    "[" * 50 + "0" + "]" * 50,
    "é" * (128 * 1024 + 1),
])
def test_rejects_duplicate_json_oversize_and_nesting(repo, content):
    root, _, dest = repo
    before = snapshot(dest.parent)
    with pytest.raises(ValueError):
        request(root, "dest", "preview", content=content)
    assert snapshot(dest.parent) == before


def test_requires_matching_local_pin(repo):
    root, _, dest = repo
    content = json.dumps(exported(root)["pack"])
    write(dest, "policy-secrets", body="Different from the pinned local policy.")
    with pytest.raises(ValueError, match="differs from its pin"):
        request(root, "dest", "preview", content=content)


def test_rejects_triple_hyphens_in_frontmatter_and_preserves_body_rules(repo):
    root, source, dest = repo
    body = "Use meters.\n\n---\n\nKeep the pivot at the base."
    write(source, "role-artist", "role", body, required_ids=["policy-first"],
          output_contract="mesh --- dimensions")
    with pytest.raises(ValueError, match="frontmatter cannot contain a triple hyphen"):
        exported(root)

    write(source, "role-artist", "role", body, required_ids=["policy-first"], output_contract="mesh dimensions")
    pack = exported(root)["pack"]
    item = pack["items"][-1]
    item["markdown"] = item["markdown"].replace("mesh dimensions", "mesh --- dimensions")
    item["sha256"] = hashlib.sha256(item["markdown"].encode()).hexdigest()
    with pytest.raises(ValueError, match="frontmatter cannot contain a triple hyphen"):
        request(root, "dest", "preview", content=json.dumps(pack))

    content = json.dumps(exported(root)["pack"])
    preview = request(root, "dest", "preview", content=content)
    request(root, "dest", "apply", content=content, token=preview["token"])
    card = (dest / "roles" / "role-artist.md").read_text(encoding="utf-8")
    assert body in card
    assert _parse_frontmatter(card)["required_ids"] == ["policy-first"]


def test_conflict_suffix_keeps_frontmatter_safe_for_id_with_trailing_hyphens(repo):
    root, source, dest = repo
    key = "policy-end--"
    write(source, key)
    write(dest, key, body="This organization uses a different instruction.")
    content = json.dumps(request(root, "source", "export", kind="policy", id=key)["pack"])
    item = request(root, "dest", "preview", content=content)["items"][0]
    assert item["target_id"] == "policy-end-imported"
    assert _parse_frontmatter(item["markdown"])["id"] == item["target_id"]


def test_local_exclusions_and_private_metadata(repo):
    root, source, _ = repo
    data = source.parent / "data"
    data.mkdir()
    (data / "pack-exclusions.txt").write_text("# local library only\npolicy-first\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outside the portable library"):
        exported(root)
    (data / "pack-exclusions.txt").unlink()
    write(source, "policy-first", private=True)
    with pytest.raises(ValueError, match="outside the portable library"):
        exported(root)


def test_approved_feedback_is_portable_and_reuses_its_live_origin(repo):
    root, source, dest = repo
    local_id = "policy-feedback-" + "a" * 32
    write(source / "proposals", local_id, body="Draft guidance is still awaiting approval.")
    write(source, "role-artist", "role", required_ids=[local_id])
    with pytest.raises(ValueError, match="Unavailable"):
        exported(root)
    write(source, local_id, body="Set the asset pivot at its base.")
    pack = exported(root)["pack"]
    learned = pack["items"][0]["id"]
    content = json.dumps(pack)
    assert learned.startswith("policy-learned-") and local_id not in content
    assert "Set the asset pivot at its base." in content
    assert "awaiting approval" not in content
    local = request(root, "source", "preview", content=content)
    assert [item["action"] for item in local["items"]] == ["reuse", "reuse"]
    assert local["items"][0]["target_id"] == local_id
    destination = request(root, "dest", "preview", content=content)
    request(root, "dest", "apply", content=content, token=destination["token"])
    assert (dest / f"{learned}.md").is_file()
    assert not (dest / f"{local_id}.md").exists()


def test_yaml_aliases_in_live_library_do_not_block_pack_operations(repo):
    root, source, dest = repo
    for knowledge in (source, dest):
        path = write(knowledge, "policy-yaml-alias")
        text = path.read_text(encoding="utf-8")
        text = text.replace("source: studio\nowner: private@example.invalid", "owner: &author local\nsource: *author")
        path.write_text(text, encoding="utf-8")
    content = json.dumps(exported(root)["pack"])
    preview = request(root, "dest", "preview", content=content)
    request(root, "dest", "apply", content=content, token=preview["token"])

    selected = request(root, "source", "export", kind="policy", id="policy-yaml-alias")["pack"]
    item = selected["items"][0]
    assert "*author" not in item["markdown"]
    item["markdown"] = item["markdown"].replace("owner: organization", "owner: &author organization")
    item["markdown"] = item["markdown"].replace("source: organization-pack", "source: *author")
    item["sha256"] = hashlib.sha256(item["markdown"].encode()).hexdigest()
    with pytest.raises(ValueError, match="unambiguous YAML"):
        request(root, "dest", "preview", content=json.dumps(selected))


def test_identical_approved_policies_export_once_and_rewrite_dependencies(repo):
    root, source, dest = repo
    local_ids = ["policy-feedback-" + value * 32 for value in "ab"]
    for key in local_ids:
        write(source, key, body="Use the base as the pivot.")
    write(source, "role-artist", "role", required_ids=[local_ids[0], "policy-first", local_ids[1]])
    pack = exported(root)["pack"]
    learned = pack["items"][0]["id"]
    assert [item["id"] for item in pack["items"]] == [learned, "policy-first", "role-artist"]
    assert learned.startswith("policy-learned-")
    assert _parse_frontmatter(pack["items"][-1]["markdown"])["required_ids"] == [learned, "policy-first"]
    content = json.dumps(pack)
    preview = request(root, "dest", "preview", content=content)
    request(root, "dest", "apply", content=content, token=preview["token"])
    assert (dest / f"{learned}.md").is_file()


@pytest.mark.parametrize("failure_at", ["policy-first.md", "policy-second.md", "role-artist.md", "org.yaml"])
def test_rolls_back_after_write_failure(repo, monkeypatch, failure_at):
    root, _, dest = repo
    content = json.dumps(exported(root)["pack"])
    preview = request(root, "dest", "preview", content=content)
    before = snapshot(dest.parent)
    original = authoring._atomic_write_bytes

    def fail(path, data):
        if path.name == failure_at:
            raise OSError("synthetic write failure")
        original(path, data)

    monkeypatch.setattr(authoring, "_atomic_write_bytes", fail)
    with pytest.raises(ValueError, match="storage"):
        request(root, "dest", "apply", content=content, token=preview["token"])
    assert snapshot(dest) == {key.removeprefix("knowledge/"): value for key, value in before.items() if key.startswith("knowledge/")}
    assert (dest.parent / "org.yaml").read_bytes() == before["org.yaml"]
    assert not (dest / "roles").exists()
    assert not (dest.parent / "data" / packs._JOURNAL).exists()


def test_preview_recovers_interrupted_transaction(repo, monkeypatch):
    root, _, dest = repo
    content = json.dumps(exported(root)["pack"])
    preview = request(root, "dest", "preview", content=content)
    original = authoring._atomic_write_bytes

    def interrupt_after_manifest(path, data):
        original(path, data)
        if path.name == "org.yaml":
            raise OSError("interrupted immediately after write")

    def interrupted(_org):
        raise OSError("interrupted before cleanup")

    with monkeypatch.context() as patch:
        patch.setattr(authoring, "_atomic_write_bytes", interrupt_after_manifest)
        patch.setattr(packs, "_rollback", interrupted)
        with pytest.raises(ValueError, match="storage"):
            request(root, "dest", "apply", content=content, token=preview["token"])
    assert (dest / "roles" / "role-artist.md").is_file()
    assert request(root, "dest", "preview", content=content) == preview
    assert not (dest / "roles").exists()
    assert not (dest.parent / "data" / packs._JOURNAL).exists()
