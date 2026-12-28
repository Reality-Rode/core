from pathlib import Path


def test_discovery_without_auth_policy(tmp_path, monkeypatch):
    from pipeline import flow, export_ui, role_injection_export, closedloop_harvest, page_notes
    from knowledge import mcp_server
    from realityrode_runtime import mcp_client, knowledge_tools

    monkeypatch.setattr(mcp_server, '_BOUND_ORG', None)
    monkeypatch.setenv('RR_ORG', 'default')
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="test"\n')
    (tmp_path / 'packages/pipeline/src/pipeline').mkdir(parents=True)
    (tmp_path / 'knowledge').mkdir()
    fake = tmp_path / 'packages/pipeline/src/pipeline/module.py'
    for module in (flow, export_ui, role_injection_export, closedloop_harvest, page_notes, mcp_server, mcp_client, knowledge_tools):
        monkeypatch.setattr(module, '__file__', str(fake))
    assert flow.find_knowledge_dir() == tmp_path / 'knowledge'
    assert export_ui._find_core_root() == tmp_path
    assert role_injection_export._find_knowledge_dir() == tmp_path / 'knowledge'
    assert closedloop_harvest._find_repo_root() == tmp_path
    assert page_notes._find_repo_root() == tmp_path
    assert mcp_server._get_store().knowledge_dir == tmp_path / 'knowledge'
    assert mcp_client._find_repo_root() == tmp_path
    assert knowledge_tools._find_corpus() == tmp_path / 'knowledge'
