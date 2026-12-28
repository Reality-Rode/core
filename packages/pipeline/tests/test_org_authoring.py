import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from pipeline.orgs import create
from pipeline import authoring, drafter, page_notes

ROOT = Path(__file__).resolve().parents[3]

@pytest.fixture
def repo(tmp_path, monkeypatch):
    shutil.copytree(ROOT / 'templates', tmp_path / 'templates')
    monkeypatch.setattr('pipeline.orgs.subprocess.run', lambda *a, **k: SimpleNamespace(returncode=0, stdout='abc\n'))
    create(tmp_path, 'studio', 'Studio')
    monkeypatch.delenv('RR_ORG', raising=False)
    return tmp_path


def test_authoring_scopes_and_rejects_override(repo, capsys):
    assert authoring.main(['--repo', str(repo), '--org', 'studio', 'list']) == 0
    assert json.loads(capsys.readouterr().out)['proposals'] == []
    assert authoring.main(['--repo', str(repo), '--org', 'studio', '--knowledge-dir', str(repo / 'knowledge'), 'list']) == 1
    assert 'overrides' in capsys.readouterr().out
    assert authoring.main(['--repo', str(repo), '--org', 'missing', 'list']) == 1


def test_drafter_scoped_provider_config(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    (repo / '.reality-rode').mkdir()
    (repo / '.reality-rode/drafter.json').write_text(json.dumps({'default_provider': 'foreign', 'providers': {'foreign': {'adapter': 'mock'}}}))
    assert drafter.main(['--repo', str(repo), '--org', 'studio', 'providers']) == 0
    assert 'foreign' not in capsys.readouterr().out
    assert drafter.main(['--repo', str(repo), '--org', 'missing', 'providers']) == 1


def test_notes_scoped_and_rejects_forged_ids(repo, monkeypatch, capsys):
    import io
    monkeypatch.setattr(page_notes, '_default_refresh', lambda *a: None)
    monkeypatch.setattr('sys.stdin', io.StringIO(json.dumps({'action':'create', 'title':'Studio note', 'body':'Hello'})))
    assert page_notes.main(['--repo', str(repo), '--org', 'studio']) == 0
    response = json.loads(capsys.readouterr().out)
    assert (repo / 'orgs/studio/knowledge/proposals' / (response['id'] + '.md')).is_file()
    assert not (repo / 'knowledge/proposals' / (response['id'] + '.md')).exists()
    note = repo / 'orgs/studio/knowledge/proposals/forged.md'
    note.write_text('---\nid: ../../escape\n---\n')
    with pytest.raises(ValueError, match='mismatch'):
        page_notes.accept_note('forged', note.parent, note.parent.parent)
    assert not (repo / 'orgs/escape.md').exists()
