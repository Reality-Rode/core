"""The local Studio owner's Guides authoring contract."""
import hashlib
import json

import pytest
import yaml

from pipeline.authoring import main
from pipeline.guide_library import GuideLibrary
from pipeline.org_context import resolve_org
from pipeline.studio_guides import studio_guides


def _write_yaml(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value), encoding="utf-8")


def _knowledge(root, kind, identifier, **fields):
    path = root / "knowledge" / f"{kind}s" / f"{identifier}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = yaml.safe_dump({"type": kind, "id": identifier, **fields})
    path.write_bytes(f"---\n{metadata}---\n\n# {identifier}\n".encode())
    return path


@pytest.fixture
def studio(tmp_path):
    team = {"id": "imports", "name": "Imports", "role_ids": ["importer", "reviewer"], "workflow_ids": ["catalog"]}
    other = {"id": "other-team", "name": "Other", "role_ids": ["other-role"], "workflow_ids": []}
    for root in (tmp_path, tmp_path / "orgs" / "second-org"):
        _knowledge(root, "role", "importer", required_ids=["duplicates"])
        _knowledge(root, "role", "reviewer")
        _knowledge(root, "role", "other-role")
        _knowledge(root, "policy", "duplicates")
        _knowledge(root, "workflow", "catalog", steps=["importer", "reviewer"])
    _write_yaml(tmp_path / "data" / "teams.yaml", {"teams": [team, other]})
    _write_yaml(tmp_path / "orgs" / "second-org" / "org.yaml", {
        "id": "second-org", "name": "Second Organization", "teams": [team],
        "active_roles": ["importer", "reviewer"],
    })

    def submit(action, team_id="imports", org="default", **payload):
        return studio_guides(resolve_org(tmp_path, org), {"action": action, "team_id": team_id, **payload})

    return tmp_path, submit


def _document(sections=(), links=()):
    return {
        "guide_id": "supplier", "team_id": "imports", "title": "Import a supplier catalog",
        "description": "Use for a supplier CSV with new or changed items.",
        "owner": "Inventory team", "tags": ["supplier"],
        "steps": [
            {"step_id": "map", "title": "Map columns", "action": "Map the input columns.",
             "success_check": "All columns are mapped.", "failure_guidance": "Ask the supplier.", "section_ids": []},
            {"step_id": "validate", "title": "Validate product IDs", "action": "Count distinct IDs.",
             "success_check": "Both counts match.", "failure_guidance": "Block the step and inspect the examples.",
             "section_ids": [section["section_id"] for section in sections]},
            {"step_id": "correct", "title": "Correct the mapping", "action": "Correct and recheck the draft.",
             "success_check": "The draft matches the source.", "failure_guidance": "Inspect the input.",
             "section_ids": []},
            {"step_id": "review", "title": "Reconcile totals", "action": "Compare current and previous totals.",
             "success_check": "Totals match.", "failure_guidance": "Record a discrepancy.", "section_ids": []},
        ],
        "sections": list(sections), "links": list(links),
    }


def test_discover_and_import_only_selected_lessons(studio, monkeypatch):
    from pipeline import guide_fetch

    _, request = studio
    url = "https://example.org/course/"
    calls = []

    def fetch(target, remaining, deadline):
        calls.append(target)
        html = ('<main><h1>Catalog</h1><a href="first/">Map fields</a><a href="other/">Other</a></main>'
                if target == url else
                '<article><h1>Map fields</h1><ol><li>Check supplier IDs.</li><li>Review totals.</li></ol>'
                '<img src="map.png" alt="Mapping diagram"></article>')
        return {"name": "lesson", "kind": "html", "text": html, "url": target}

    monkeypatch.setattr(guide_fetch, "_fetch", fetch)
    with pytest.raises(ValueError):
        request("discover", team_id="absent", url=url)
    assert calls == []
    found = request("discover", url=url)
    assert calls == [url]
    assert [entry["url"] for entry in found["links"]] == [url + "first/", url + "other/"]
    doc = request("import", guide_id="new", sources=[], urls=[url + "first/"])["document"]
    assert calls == [url, url + "first/"]
    assert doc["team_id"] == "imports" and not doc["links"]
    assert len(doc["steps"]) == 2
    assert url + "first/map.png" in json.dumps(doc)
    assert not request("list")["guides"]


def test_studio_publish_revision_preserves_a_blocked_checkpoint(studio):
    root, request = studio
    targets = [row["link"] for row in request("list")["targets"]]
    links = [{"role_id": "importer"}, {"policy_id": "duplicates"}]
    links.extend(link for link in targets if link.get("workflow_id") == "catalog" and link.get("position") == 1)
    assert len(links) == 3 and all(link in targets for link in links)

    marker = "Duplicate ID examples"
    manual = "# ID formats\n\nUse a vendor prefix.\n\n# Duplicate ID examples\n\nCorrect the mapping.\n"
    sections = request("split", markdown=manual, existing_sections=[])["sections"]
    assert [row["title"] for row in sections] == ["ID formats", marker]
    renamed = request("split", markdown=manual.replace(marker, "Worked example"), existing_sections=sections)["sections"]
    assert [row["section_id"] for row in renamed] == [row["section_id"] for row in sections]

    document = _document(sections, links)
    draft = request("save", document=document, expected_version=0)["guide"]
    for revision in range(1, 4):
        result = request("preview", document=draft["draft"], step_id="validate")
        assert result["preview"]["summary"]["revision"] == revision
        assert result["preview"]["step"]["step"]["success_check"] == "Both counts match."
        assert not result["preview"]["errors"]
        assert not result["stale_links"]
        draft = request("publish", guide_id="supplier", expected_version=draft["version"])["guide"]
        assert draft["published_revision"] == revision

    library = GuideLibrary(root / "data", "imports")
    context = {"run_id": "run", "work_id": "item", "actor": "importer"}
    guide = {"guide_id": "supplier"}
    initial = library.request(context, {"action": "read", **guide})
    assert initial["revision"] == 3 and initial["step"]["step_id"] == "map"
    passed = library.request(context, {"action": "checkpoint", **guide, "request_id": "pass-map",
                                      "expected_version": 0, "status": "completed"})["checkpoint"]
    blocked = library.request(context, {"action": "checkpoint", **guide, "request_id": "block-ids",
                                       "expected_version": passed["version"], "status": "blocked",
                                       "section_id": sections[-1]["section_id"]})["checkpoint"]
    assert blocked["step_id"] == "validate"
    assert blocked["last_completed_step_id"] == "map"

    document["sections"] = renamed
    draft = request("save", document=document, expected_version=draft["version"])["guide"]
    published = request("publish", guide_id="supplier", expected_version=draft["version"])["guide"]
    assert published["published_revision"] == 4 and len(published["revisions"]) == 4
    resumed = library.request(context, {"action": "resume", **guide})["checkpoint"]
    assert resumed == blocked and resumed["revision"] == 3 and resumed["status"] == "blocked"
    example = library.request(context, {"action": "read", **guide, "section_id": resumed["section_id"]})
    assert example["section"]["title"] == marker
    next_item = library.request({**context, "work_id": "next"}, {"action": "read", **guide})
    assert next_item["revision"] == 4

    request("withdraw", guide_id="supplier", expected_version=published["version"])
    with pytest.raises(ValueError, match="unavailable"):
        library.request(context, {"action": "resume", **guide})


def test_studio_refuses_missing_scope_cross_team_writes_and_foreign_links(studio):
    _, request = studio
    with pytest.raises(ValueError, match="installed team"):
        request("list", team_id="undeclared")
    with pytest.raises(ValueError, match="team must match"):
        request("save", team_id="other-team", document=_document(), expected_version=0)
    with pytest.raises(ValueError, match="request fields"):
        request("list", data_dir="untrusted")
    assert {"role_id": "other-role"} not in [row["link"] for row in request("list")["targets"]]

    doc = _document(links=[{"role_id": "other-role"}])
    saved = request("save", document=doc, expected_version=0)["guide"]
    assert request("preview", document=doc, step_id=None)["stale_links"] == [0]
    with pytest.raises(ValueError, match="stale team links"):
        request("publish", guide_id="supplier", expected_version=saved["version"])
    assert request("list", team_id="other-team")["guides"] == []
    assert request("list", org="second-org")["guides"] == []
    with pytest.raises(ValueError, match="unavailable"):
        request("get", guide_id="supplier", org="second-org")


def test_studio_flags_legacy_link_after_reorder_and_rejects_outdated_writes(studio):
    root, request = studio
    path = root / "knowledge" / "workflows" / "catalog.md"
    first = next(row["link"] for row in request("list")["targets"] if row["link"].get("position") == 0)
    assert first == {"workflow_id": "catalog", "workflow_revision": hashlib.sha256(path.read_bytes()).hexdigest(),
                     "position": 0, "role_id": "importer"}
    document = _document(links=[first])
    saved = request("save", document=document, expected_version=0)["guide"]
    with pytest.raises(ValueError, match="[Rr]eload"):
        request("save", document=document, expected_version=0)
    _knowledge(root, "workflow", "catalog", steps=["reviewer", "importer"])
    assert request("preview", document=document, step_id="map")["stale_links"] == [0]
    with pytest.raises(ValueError, match="stale team links"):
        request("publish", guide_id="supplier", expected_version=saved["version"])


def test_studio_reports_broken_references_before_publication(studio):
    _, request = studio
    document = _document()
    document["steps"][1]["section_ids"] = ["removed-reference"]
    saved = request("save", document=document, expected_version=0)["guide"]
    preview = request("preview", document=document, step_id="validate")
    assert preview["preview"]["errors"] == ["Step 2 has a broken reference."]
    with pytest.raises(ValueError, match="broken reference"):
        request("publish", guide_id="supplier", expected_version=saved["version"])


def test_authoring_command_requires_explicit_organization_and_preserves_inert_source(studio, monkeypatch, capsys):
    root, request = studio
    document = _document([{"section_id": "example", "title": "Example",
                            "body": "# Café\n\n<img src='https://example.invalid/pixel'>\n"}])
    request("save", document=document, expected_version=0)
    monkeypatch.setattr("pipeline.authoring._read_stdin_json",
                        lambda: {"action": "get", "team_id": "imports", "guide_id": "supplier"})
    assert main(["--repo", str(root), "guides"]) == 1
    assert "explicit organization" in json.loads(capsys.readouterr().out)["error"]
    assert main(["--repo", str(root), "--org", "default", "guides"]) == 0
    assert json.loads(capsys.readouterr().out)["guide"]["draft"]["sections"] == document["sections"]
