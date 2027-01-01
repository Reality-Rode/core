import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from pipeline import session_hook
from pipeline.orgs import create
from pipeline.org_context import resolve_org

ROOT = Path(__file__).resolve().parents[3]

@pytest.fixture
def org_repo(tmp_path, monkeypatch):
    shutil.copytree(ROOT / 'templates', tmp_path / 'templates')
    monkeypatch.setattr('pipeline.orgs.subprocess.run', lambda *a, **k: SimpleNamespace(returncode=0, stdout='abc\n'))
    create(tmp_path, 'studio', 'Studio')
    monkeypatch.setattr(session_hook, 'find_core_root', lambda: tmp_path)
    monkeypatch.setattr(session_hook.git_enforcement, 'snapshot', lambda *_: {})
    monkeypatch.delenv('RR_ORG', raising=False)
    return tmp_path


def test_session_org_binding_and_path_override(org_repo, capsys):
    assert session_hook.main(['admit', '--org', 'studio', '--session', 's', '--task', 'implement feature']) == 0
    admitted = json.loads(capsys.readouterr().out)
    assert admitted['org_id'] == 'studio'
    state_path = org_repo / 'orgs/studio/data/role-sessions/s.json'
    state = json.loads(state_path.read_text())
    assert state['org_id'] == 'studio'
    assert session_hook.main(['show', '--org', 'default', '--session', 's']) == 1
    capsys.readouterr()
    state['org_id'] = 'default'
    state_path.write_text(json.dumps(state))
    assert session_hook.main(['show', '--org', 'studio', '--session', 's']) == 1
    assert 'does not match' in capsys.readouterr().out
    assert session_hook.main(['--data-dir', str(org_repo / 'data'), 'show', '--org', 'studio', '--session', 's']) == 1
    assert 'overrides' in capsys.readouterr().out
    assert session_hook.main(['show', '--org', 'missing', '--session', 's']) == 1


def test_switch_creates_org_bound_session_and_rejects_foreign_state(org_repo, capsys):
    assert session_hook.main(['switch', '--org', 'studio', '--session', 'new', '--role', 'role-implementer']) == 0
    assert json.loads(capsys.readouterr().out)['org_id'] == 'studio'
    state_path = org_repo / 'orgs/studio/data/role-sessions/new.json'
    state = json.loads(state_path.read_text())
    assert state['org_id'] == 'studio'
    state['org_id'] = 'default'
    state_path.write_text(json.dumps(state))
    assert session_hook.main(['switch', '--org', 'studio', '--session', 'new', '--role', 'role-implementer']) == 1
    assert 'does not match' in capsys.readouterr().out
    assert json.loads(state_path.read_text())['org_id'] == 'default'


def test_named_export_uses_org_paths_and_never_root_traces(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui
    org = resolve_org(org_repo, 'studio')
    traces = org_repo / 'traces'
    traces.mkdir()
    (traces / 'policy-spans.jsonl').write_text(json.dumps({'trace_id': 'private-default', 'event': 'trace_start', 'name': 'private-default'}) + '\n')
    monkeypatch.setattr(export_ui, '_find_core_root', lambda: org_repo)
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    seen = {}
    def benchmark(**kw):
        seen.update(kw)
        raise ValueError('no cases')
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', benchmark)
    out = tmp_path / 'out'
    export_ui.export_ui(out, org=org)
    assert seen['suite_dir'] == org.org_root / org.manifest.evals.injection_suite
    assert 'private-default' not in (out / 'traces.json').read_text()
    with pytest.raises(ValueError, match='overrides'):
        export_ui.export_ui(out, org=org, data_dir=org_repo / 'data')


def test_org_mcp_binding_is_stable(org_repo, monkeypatch):
    from knowledge import mcp_server
    monkeypatch.setattr(mcp_server, '_BOUND_ORG', None)
    mcp_server._bind_org('studio', org_repo)
    monkeypatch.setenv('RR_ORG', 'default')
    assert mcp_server._get_store().knowledge_dir == org_repo / 'orgs/studio/knowledge'
    with pytest.raises(ValueError):
        mcp_server._bind_org('missing', org_repo)


def test_runs_filter_and_dedup_by_org(tmp_path):
    from pipeline.dashboard_export import load_live_runs
    rows = [{'id': 'same', 'org_id': 'default', 'task_id': 'root'},
            {'id': 'same', 'org_id': 'studio', 'task_id': 'studio'}]
    (tmp_path / 'role-runs.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
    assert len(load_live_runs([tmp_path])) == 2
    assert [r['task_id'] for r in load_live_runs([tmp_path], org_id='studio')] == ['studio']


def test_export_uses_manifest_role_evals(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui
    import yaml
    manifest_path = org_repo / 'orgs/studio/org.yaml'
    manifest = yaml.safe_load(manifest_path.read_text())
    manifest['evals']['role_evals'] = 'evals/custom-roles'
    manifest_path.write_text(yaml.safe_dump(manifest))
    org = resolve_org(org_repo, 'studio')
    seen = []
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: seen.append(kw) or [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: seen.append(kw) or [])
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', lambda **kw: (_ for _ in ()).throw(ValueError('no cases')))
    export_ui.export_ui(tmp_path / 'out', org=org)
    assert all(item['evals_dir'] == org.org_root / 'evals/custom-roles' for item in seen)
    assert all(item['knowledge_dir'] == org.knowledge_dir for item in seen)
    assert seen[0]['include_trace_candidate'] is True
    assert 'include_trace_candidate' not in seen[1]


def test_export_cli_default_uses_selected_repo(org_repo, monkeypatch):
    from pipeline import export_ui
    captured = {}
    monkeypatch.setattr(export_ui, 'export_ui', lambda dest, **kw: captured.update(dest=dest, **kw))
    assert export_ui.main(['--org', 'default', '--repo', str(org_repo)]) == 0
    assert captured['dest'] == org_repo / 'dashboard/public/data'
    assert captured['org'].code_root == org_repo


def test_export_default_sources_use_selected_repo(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui
    org = resolve_org(org_repo, 'default')
    seen = {}
    monkeypatch.setattr(export_ui, '_find_core_root', lambda: tmp_path / 'wrong')
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: seen.update(kw) or [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', lambda **kw: (_ for _ in ()).throw(ValueError('no cases')))
    monkeypatch.setattr(export_ui, 'discover_data_dirs', lambda root, data_dir=None: seen.update(root=root) or [])
    from pipeline import usage
    monkeypatch.setattr(usage, 'collect', lambda root, **kw: {})
    export_ui.export_ui(tmp_path / 'out', org=org)
    assert seen['root'] == org_repo
    assert seen['knowledge_dir'] == org_repo / 'knowledge'


def test_named_usage_contains_only_bound_sessions(org_repo, tmp_path, monkeypatch):
    from pipeline import usage
    org = resolve_org(org_repo, 'studio')
    sessions = org.data_dir / 'role-sessions'
    sessions.mkdir(parents=True)
    (sessions / 'ours.json').write_text(json.dumps({'org_id': 'studio', 'task': 'studio task', 'meter': {'source': 'unavailable'}}))
    (sessions / 'foreign.json').write_text(json.dumps({'org_id': 'default', 'task': 'private default', 'meter': {'source': 'unavailable'}}))
    monkeypatch.setattr(usage, 'logs', lambda *a: [])
    monkeypatch.setattr(usage, '_log_scopes', lambda root: ([root], None))
    result = usage.collect(org_repo, org_id='studio', data_dir=org.data_dir)
    assert [row['sessions'] for row in result['rows']] == [['ours']]
    assert 'private default' not in json.dumps(result)


def test_named_export_writes_usage(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui, usage
    org = resolve_org(org_repo, 'studio')
    seen = {}
    monkeypatch.setattr(usage, 'collect', lambda root, **kw: seen.update(root=root, **kw) or {'rows': [], 'missing': [], 'pricing': []})
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', lambda **kw: (_ for _ in ()).throw(ValueError('no cases')))
    out = tmp_path / 'out'
    export_ui.export_ui(out, org=org)
    assert json.loads((out / 'usage.json').read_text())['rows'] == []
    assert seen == {'root': org_repo, 'org_id': 'studio', 'data_dir': org.data_dir, 'keep_receipts': False}


def test_named_usage_excludes_unbound_log_turns(org_repo, tmp_path, monkeypatch):
    from pipeline import usage
    org = resolve_org(org_repo, 'studio')
    sessions = org.data_dir / 'role-sessions'
    sessions.mkdir(parents=True)
    (sessions / 'ours.json').write_text(json.dumps({'org_id': 'studio', 'usage_turns': ['owned']}))
    log = tmp_path / 'log.jsonl'
    log.write_text(json.dumps({'payload': {'cwd': str(org_repo), 'id': 'thread'}}) + '\n')
    monkeypatch.setattr(usage, 'logs', lambda *a: [log])
    monkeypatch.setattr(usage, '_log_scopes', lambda root: ([root], None))
    monkeypatch.setattr(usage, 'turns', lambda _: iter([{'turn': 'owned', 'created': '1', 'usage': None}, {'turn': 'foreign', 'created': '2', 'usage': None}]))
    result = usage.collect(org_repo, org_id='studio', data_dir=org.data_dir)
    assert [row['id'] for row in result['rows']] == ['owned']


def test_named_export_uses_custom_default_workflow(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui
    import yaml
    manifest_path = org_repo / 'orgs/studio/org.yaml'
    manifest = yaml.safe_load(manifest_path.read_text())
    manifest['default_workflow'] = 'custom-release'
    manifest_path.write_text(yaml.safe_dump(manifest))
    org = resolve_org(org_repo, 'studio')
    workflows = org.knowledge_dir / 'workflows'
    (workflows / 'custom-release.md').write_text("---\nid: custom-release\ntype: workflow\nsource: internal\nowner: team\nconfidence: 0.9\neffective_from: 2026-01-01\nsteps: [role-implementer, role-reviewer]\n---\n")
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', lambda **kw: (_ for _ in ()).throw(ValueError('no cases')))
    out = tmp_path / 'custom-out'
    export_ui.export_ui(out, org=org)
    workflow = json.loads((out / 'workflow.json').read_text())
    assert workflow['workflow_id'] == 'custom-release'
    assert workflow['role_id'] == 'role-implementer'
    assert [step['role_id'] for step in workflow['steps']] == ['role-implementer', 'role-reviewer']


def test_default_export_binds_usage_to_default_org(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui, usage
    seen = {}
    monkeypatch.setattr(usage, 'collect', lambda root, **kw: seen.update(root=root, **kw) or {})
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'run_injection_benchmark', lambda **kw: (_ for _ in ()).throw(ValueError('no cases')))
    export_ui.export_ui(tmp_path / 'default-out', org=resolve_org(org_repo, 'default'))
    assert seen == {'root': org_repo, 'org_id': 'default', 'data_dir': org_repo / 'data', 'keep_receipts': False}


def test_usage_turns_are_isolated_in_both_directions(org_repo, tmp_path, monkeypatch):
    from pipeline import usage
    default_data = org_repo / 'data'
    studio_data = resolve_org(org_repo, 'studio').data_dir
    for data, state in [(default_data, {'usage_turns': ['default-turn']}),
                        (studio_data, {'org_id': 'studio', 'usage_turns': ['studio-turn']})]:
        sessions = data / 'role-sessions'
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / 'session.json').write_text(json.dumps(state))
    log = tmp_path / 'turns.jsonl'
    log.write_text(json.dumps({'payload': {'cwd': str(org_repo), 'id': 'thread'}}) + '\n')
    monkeypatch.setattr(usage, 'logs', lambda *a: [log])
    monkeypatch.setattr(usage, '_log_scopes', lambda root: ([root], None))
    monkeypatch.setattr(usage, 'turns', lambda _: iter([{'turn': turn, 'created': '1', 'usage': None} for turn in ['default-turn', 'studio-turn', 'unbound-turn']]))
    for org_id, data in [('default', default_data), ('studio', studio_data)]:
        result = usage.collect(org_repo, org_id=org_id, data_dir=data)
        assert [row['id'] for row in result['rows']] == [f'{org_id}-turn']


def test_default_usage_discovers_worktrees_and_filters_organizations(org_repo, tmp_path, monkeypatch):
    from pipeline import usage
    primary = org_repo / 'data'
    sibling = tmp_path / 'sibling-data'
    for data, name, state in [
        (primary, 'collision', {'org_id': 'studio', 'usage_turns': ['foreign']}),
        (sibling, 'collision', {'usage_turns': ['legacy-default']}),
        (sibling, 'other', {'org_id': 'default', 'usage_turns': ['default']}),
        (sibling, 'named', {'org_id': 'studio', 'usage_turns': ['foreign2']}),
    ]:
        sessions = data / 'role-sessions'
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / f'{name}.json').write_text(json.dumps(state))
    log = tmp_path / 'worktree-log.jsonl'
    log.write_text(json.dumps({'payload': {'cwd': str(org_repo), 'id': 'thread'}}) + '\n')
    monkeypatch.setattr(usage, '_session_dirs', lambda root, data: [primary, sibling])
    monkeypatch.setattr(usage, 'logs', lambda *a: [log])
    monkeypatch.setattr(usage, '_log_scopes', lambda root: ([root], None))
    monkeypatch.setattr(usage, 'turns', lambda _: iter([{'turn': turn, 'created': '1', 'usage': None} for turn in ['legacy-default', 'default', 'foreign', 'foreign2']]))
    result = usage.collect(org_repo, org_id='default', data_dir=primary)
    assert {row['id'] for row in result['rows']} == {'legacy-default', 'default'}


def test_named_eval_references_use_only_selected_org_activity(org_repo, tmp_path, monkeypatch):
    from pipeline import export_ui
    org = resolve_org(org_repo, 'studio')
    org.data_dir.mkdir(exist_ok=True)
    common = {'id': 'run-shared-1', 'agent_id': 'role-reviewer', 'passed': True}
    rows = [
        {**common, 'task_id': 'Foreign version', 'org_id': 'default'},
        {**common, 'task_id': 'Local version', 'org_id': 'studio'},
        {**common, 'id': 'run-foreign-2', 'task_id': 'Foreign record', 'org_id': 'default'},
    ]
    (org.data_dir / 'role-runs.jsonl').write_text(
        ''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8',
    )
    monkeypatch.setattr(export_ui, 'role_injection_records', lambda **kw: [])
    monkeypatch.setattr(export_ui, 'role_injection_traces', lambda **kw: [])
    out = tmp_path / 'named'
    export_ui.export_ui(out, org=org)
    evals = json.loads((out / 'evals.json').read_text(encoding='utf-8'))
    traces = json.loads((out / 'traces.json').read_text(encoding='utf-8'))
    live = [row for row in evals if row['source'] == 'live_run']
    assert [row['task_id'] for row in live] == ['Local version']
    assert live[0]['record_ref'] == 'eval:studio:live_run:run-shared-1'
    assert live[0]['trace_ref'] == 'run-shared-1'
    assert [(row['id'], row['task_id']) for row in traces if row['source'] == 'live_session'] == [
        ('run-shared-1', 'Local version'),
    ]
    assert {'studio', 'recovery', 'memory', 'approval', 'shadowing'}.isdisjoint(row['source'] for row in evals)
