"""Exercise the same JSON boundary Studio uses, through to role injection."""
import io
import json
import sys

import yaml

from pipeline import authoring, injector
from pipeline.org_context import resolve_org
from pipeline.workflow_draft import workflow_draft


def test_artist_pack_round_trip(tmp_path, monkeypatch, capsys):
    def call(org, **payload):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        status = authoring.main(["--repo", str(tmp_path), "--org", org, "pack"])
        reply = json.loads(capsys.readouterr().out)
        assert status == 0 and reply["ok"], reply
        return reply

    for name, roles in (("source", "[role-artist]"), ("destination", "[]")):
        root = tmp_path / "orgs" / name
        (root / "knowledge" / "roles").mkdir(parents=True)
        (root / "org.yaml").write_text(
            f"id: {name}\nname: {name}\nactive_roles: {roles}\ndefault_workflow: null\n",
            encoding="utf-8",
        )
    source = resolve_org(tmp_path, "source").knowledge_dir
    destination = resolve_org(tmp_path, "destination").knowledge_dir

    def write(kind, doc_id, body, fields=""):
        folder = source / "roles" if kind == "role" else source
        (folder / f"{doc_id}.md").write_text(
            f"---\nid: {doc_id}\ntype: {kind}\nsource: internal\nowner: studio\n"
            f"confidence: 0.95\neffective_from: 2025-01-01\ntags: [art]\n{fields}---\n\n{body}\n",
            encoding="utf-8",
        )

    write("role", "role-artist", "Build a game-ready mesh.",
          "required_ids: [policy-scale, policy-pivot]\nallowed_tags: []\n"
          "forbidden: [publish]\noutput_contract: Mesh and dimensions\n")
    write("policy", "policy-scale", "Use metres — 1 unit per metre.")
    write("policy", "policy-pivot", "Place the pivot at the base.")
    write("policy", "policy-unrelated", "Other project instructions.")
    original = {file: file.read_bytes() for file in source.rglob("*.md")}
    pack = call("source", action="export", kind="role", id="role-artist")["pack"]
    content = json.dumps(pack, ensure_ascii=False, indent=2)
    assert "policy-unrelated" not in content
    preview = call("destination", action="preview", content=content)
    assert len(preview["items"]) == 3
    assert not list(destination.rglob("*.md"))
    call("destination", action="apply", content=content, token=preview["token"])
    assert resolve_org(tmp_path, "destination").manifest.active_roles == ["role-artist"]
    route = """---
id: crate-art
type: workflow
owner: studio
source: studio
confidence: 0.9
effective_from: 2025-01-01
schema_version: 2
steps:
- step_id: model
  role_id: role-artist
  required_policy_ids: [policy-scale, policy-pivot]
  required_checks: [artifact-nonempty]
  exclusive_paths: []
  output_contract: mesh
  attempt_limit: 1
budgets:
  max_corrective_retries_per_edge: 2
  max_rejection_events: 4
  max_transport_retries: 2
completion: {hook_id: none, require_all_steps_accepted: true}
---

Prepare a crate for the game.
"""
    draft = {"target_id": "crate-art", "artifact_markdown": route}
    assert workflow_draft(destination, draft)["roles"] == ["role-artist"]
    assert authoring.preview_proposal(kind="workflow", knowledge_dir=destination, **draft)["ok"]
    task = "Prepare a low-poly crate for engine import."
    before, after = [injector.build_pack(folder, "role-artist", task) for folder in (source, destination)]
    assert after["ok"] and after["injected_ids"] == ["role-artist", "policy-scale", "policy-pivot"]
    for field in ("injected_ids", "output_contract", "forbidden", "required_ids"):
        assert after[field] == before[field]
    # Source ownership is deliberately replaced and YAML is serialized canonically.
    # Check the full injected text against that transformation, including body whitespace.
    for local, imported in zip(before["injected"], after["injected"], strict=True):
        _, header, body = local["text"].split("---\n", 2)
        expected = yaml.safe_load(header)
        expected.update(owner="organization", source="organization-pack")
        assert imported == {**local, "text": "---\n" + yaml.safe_dump(expected) + "---\n" + body}
    repeat = call("destination", action="preview", content=content)
    assert [item["action"] for item in repeat["items"]] == ["reuse"] * 3
    assert all(file.read_bytes() == data for file, data in original.items())

    # A standalone policy can also travel back to the default library without
    # bringing the artist, the destination manifest, or the other policy.
    (tmp_path / "knowledge").mkdir()
    policy = call("destination", action="export", kind="policy", id="policy-pivot")["pack"]
    single = json.dumps(policy)
    review = call("default", action="preview", content=single)
    assert [item["target_id"] for item in review["items"]] == ["policy-pivot"]
    call("default", action="apply", content=single, token=review["token"])
    assert [file.name for file in (tmp_path / "knowledge").rglob("*.md")] == ["policy-pivot.md"]
    assert not (tmp_path / "org.yaml").exists()


def test_pack_requires_explicit_scope(tmp_path, monkeypatch, capsys):
    (tmp_path / "knowledge").mkdir()
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    for args in ([], ["--org", "default", "--knowledge-dir", str(tmp_path)]):
        assert authoring.main(["--repo", str(tmp_path), *args, "pack"]) == 1
        assert not json.loads(capsys.readouterr().out)["ok"]
