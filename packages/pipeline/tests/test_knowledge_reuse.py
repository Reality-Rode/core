"""One export reads each knowledge folder once, and still keeps its documents apart."""

from pathlib import Path

import pytest

from pipeline import injector
from pipeline.injector import build_pack, reuse_knowledge
from pipeline.role_injection_export import discover_active_docs, discover_workflows
from pipeline.session_hook import _default_workflow, _org_active_roles


def _role(body: str) -> str:
    return f"---\nid: role-writer\ntype: role\nallowed_tags: [docs]\n---\n{body}\n"


@pytest.fixture
def knowledge(tmp_path: Path) -> Path:
    folder = tmp_path / "org" / "knowledge"
    folder.mkdir(parents=True)
    (folder / "role-writer.md").write_text(_role("First"), encoding="utf-8")
    (folder / "flow.md").write_text(
        "---\nid: flow\ntype: workflow\nschema_version: 2\nsteps:\n  - role_id: role-writer\n---\n", encoding="utf-8")
    _manifest(folder, "flow")
    return folder


def _manifest(folder: Path, workflow: str) -> None:
    (folder.parent / "org.yaml").write_text(
        f"schema_version: 1\nid: org\nname: Org\nowner: local\nstatus: active\ncreated_at: '2026-01-01T00:00:00Z'\n"
        f"default_workflow: {workflow}\nactive_roles: [role-writer]\n", encoding="utf-8")


def _seen(folder: Path) -> tuple[str, str, str]:
    role = next(doc for doc in discover_active_docs(folder) if doc["id"] == "role-writer")
    return build_pack(folder, "role-writer", "write")["injected"][0]["text"], role["text"], _default_workflow(folder)


def test_an_export_keeps_what_it_read_first(knowledge):
    with reuse_knowledge():
        first = _seen(knowledge)
        (knowledge / "role-writer.md").write_text(_role("Second"), encoding="utf-8")
        _manifest(knowledge, "other")
        assert _seen(knowledge) == first
    # Everything outside an export, and the next export, reads the current files.
    assert "Second" in _seen(knowledge)[0]
    with reuse_knowledge():
        pack, role, workflow = _seen(knowledge)
    assert "Second" in pack and "Second" in role and workflow == "other"


def test_each_folder_is_kept_apart(knowledge, tmp_path):
    other = tmp_path / "second" / "knowledge"
    other.mkdir(parents=True)
    (other / "role-writer.md").write_text(_role("Elsewhere"), encoding="utf-8")
    with reuse_knowledge():
        assert "First" in build_pack(knowledge, "role-writer", "write")["injected"][0]["text"]
        assert "Elsewhere" in build_pack(other, "role-writer", "write")["injected"][0]["text"]
        assert len(discover_active_docs(other)) == 1


def test_changing_a_returned_document_does_not_reach_the_next_caller(knowledge):
    with reuse_knowledge():
        assert discover_workflows(knowledge)[0]["steps"] == ["role-writer"]
        for doc in discover_active_docs(knowledge):
            doc["frontmatter"].clear()
            doc["allowed_tags"].append("changed")
        _org_active_roles(knowledge).clear()
        role = next(doc for doc in discover_active_docs(knowledge) if doc["id"] == "role-writer")
        assert role["allowed_tags"] == ["docs"] and role["frontmatter"]["id"] == "role-writer"
        assert discover_workflows(knowledge)[0]["steps"] == ["role-writer"]
        assert _org_active_roles(knowledge) == {"role-writer"}


def test_an_export_parses_each_document_once_for_its_packs(knowledge, monkeypatch):
    reads = []
    parse = injector._parse_md
    monkeypatch.setattr(injector, "_parse_md", lambda path: reads.append(path) or parse(path))
    with reuse_knowledge():
        for task in ("one", "two", "three"):
            assert build_pack(knowledge, "role-writer", task)["ok"]
    assert len(reads) == 2
