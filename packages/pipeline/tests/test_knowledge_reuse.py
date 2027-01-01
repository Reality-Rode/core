"""The injection checks in an export read each knowledge folder once, and keep its documents apart."""

from pathlib import Path

import pytest

from pipeline import export_ui, injector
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


def test_reuse_keeps_what_it_read_first(knowledge):
    with reuse_knowledge():
        first = _seen(knowledge)
        (knowledge / "role-writer.md").write_text(_role("Second"), encoding="utf-8")
        _manifest(knowledge, "other")
        assert _seen(knowledge) == first
    # Everything outside it, and the next reuse, reads the current files.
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


def test_packs_parse_each_document_once(knowledge, monkeypatch):
    reads = []
    parse = injector._parse_md
    monkeypatch.setattr(injector, "_parse_md", lambda path: reads.append(path) or parse(path))
    with reuse_knowledge():
        for task in ("one", "two", "three"):
            assert build_pack(knowledge, "role-writer", task)["ok"]
    assert len(reads) == 2


def test_an_export_reuses_knowledge_only_for_its_injection_checks(tmp_path, monkeypatch):
    # Other checks change a folder and read it again, so they must not see the first version.
    reused = {}

    def watch(name):
        original = getattr(export_ui, name)

        def wrapper(*args, **kwargs):
            reused[name] = injector._knowledge_cache.get() is not None
            return original(*args, **kwargs)

        monkeypatch.setattr(export_ui, name, wrapper)

    for name in ("role_injection_records", "role_injection_traces", "run_injection_benchmark",
                 "project_knowledge", "outcome_evals", "finish_workflow"):
        watch(name)
    data = tmp_path / "data"
    data.mkdir()
    export_ui.export_ui(tmp_path / "out", data_dir=data, skip_usage=True)
    assert reused == {
        "role_injection_records": True, "role_injection_traces": True, "run_injection_benchmark": True,
        "project_knowledge": False, "outcome_evals": False, "finish_workflow": False,
    }
