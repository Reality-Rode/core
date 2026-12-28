import shutil
import hashlib
import multiprocessing
from pathlib import Path
from types import SimpleNamespace
import pytest
from pipeline.orgs import create, describe, list_orgs

ROOT = Path(__file__).resolve().parents[3]


def _create_org_process(root, org_id, start, results):
    from types import SimpleNamespace
    import pipeline.orgs
    pipeline.orgs.subprocess.run = lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout='abc123\n')
    start.wait()
    try:
        create(Path(root), org_id, org_id)
        results.put("created")
    except ValueError as exc:
        results.put(f"duplicate:{exc}")

@pytest.fixture
def repo(tmp_path, monkeypatch):
    shutil.copytree(ROOT / 'templates', tmp_path / 'templates')
    monkeypatch.setattr('pipeline.orgs.subprocess.run', lambda *a, **k: SimpleNamespace(returncode=0, stdout='abc123\n'))
    return tmp_path

def test_create_isolated_org_and_list(repo):
    result = create(repo, 'game-dev-studio', 'Game Dev Studio', target_repo=str(repo / 'game'))
    assert result['id'] == 'game-dev-studio'
    assert result['target_repo_root'] == str((repo / 'game').resolve())
    root = repo / 'orgs/game-dev-studio'
    assert (root / 'knowledge/roles/role-implementer.md').is_file()
    assert (root / 'evals/cases').is_dir()
    assert (root / 'data').is_dir() and (root / 'traces').is_dir()
    assert '/data/' in (root / '.gitignore').read_text()
    assert result['manifest']['template']['file_hashes']
    assert [x['id'] for x in list_orgs(repo)] == ['default', 'game-dev-studio']
    assert describe(repo, 'default')['org_root'] == str(repo)
    with pytest.raises(ValueError):
        create(repo, 'game-dev-studio', 'Duplicate')

def test_rejects_invalid_or_reserved_ids(repo):
    for name in ('../evil', 'CON', 'con', 'bad/id', 'default'):
        with pytest.raises(ValueError):
            create(repo, name, 'Bad')
    with pytest.raises(ValueError):
        describe(repo, 'missing')


def test_concurrent_case_insensitive_ids_publish_only_one_org(repo):
    context = multiprocessing.get_context("spawn")
    start = context.Event()
    results = context.Queue()
    workers = [context.Process(target=_create_org_process, args=(str(repo), org_id, start, results))
               for org_id in ("Alpha", "alpha")]
    for worker in workers:
        worker.start()
    start.set()
    for worker in workers:
        worker.join(30)
        assert worker.exitcode == 0
    outcomes = [results.get(timeout=5) for _ in workers]
    assert sum(item.startswith("duplicate:") for item in outcomes) == 1, outcomes
    assert sum(item == "created" for item in outcomes) == 1, outcomes
    published = [path for path in (repo / "orgs").iterdir()
                 if path.is_dir() and path.name.casefold() == "alpha"]
    assert len(published) == 1

@pytest.mark.parametrize('nested', [False, True])
def test_rejects_template_symlink(repo, tmp_path, nested):
    template = repo / 'templates/base-software-dev'
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'private.txt').write_text('private')
    link = template / ('knowledge/roles/linked' if nested else 'linked')
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('Symlink creation unavailable')
    with pytest.raises(ValueError, match='symbolic links'):
        create(repo, 'no-links', 'No links')
    assert not (repo / 'orgs/no-links').exists()

def test_template_edit_after_snapshot_keeps_published_hashes_consistent(repo, monkeypatch):
    template = repo / 'templates/base-software-dev'
    source = template / 'knowledge/roles/role-implementer.md'
    original_copytree = shutil.copytree
    changed = False

    def copy_then_edit(src, dst, *args, **kwargs):
        nonlocal changed
        result = original_copytree(src, dst, *args, **kwargs)
        if Path(src) == template and not changed:
            changed = True
            source.write_text('concurrent template update\n', encoding='utf8')
        return result

    monkeypatch.setattr('pipeline.orgs.shutil.copytree', copy_then_edit)
    result = create(repo, 'snapshot-org', 'Snapshot Org')
    published = repo / 'orgs/snapshot-org/knowledge/roles/role-implementer.md'
    relative = 'knowledge/roles/role-implementer.md'
    assert published.read_text(encoding='utf8') != source.read_text(encoding='utf8')
    assert result['manifest']['template']['file_hashes'][relative] == hashlib.sha256(published.read_bytes()).hexdigest()

def test_link_added_during_snapshot_is_rejected(repo, tmp_path, monkeypatch):
    template = repo / 'templates/base-software-dev'
    source = template / 'knowledge/roles/role-implementer.md'
    outside = tmp_path / 'outside.md'
    outside.write_text('outside content')
    original_copytree = shutil.copytree
    changed = False

    def copy_then_link(src, dst, *args, **kwargs):
        nonlocal changed
        result = original_copytree(src, dst, *args, **kwargs)
        if Path(src) == template and not changed:
            changed = True
            source.unlink()
            try:
                source.symlink_to(outside)
            except OSError:
                pytest.skip('Symlink creation unavailable')
        return result

    monkeypatch.setattr('pipeline.orgs.shutil.copytree', copy_then_link)
    with pytest.raises(ValueError, match='symbolic links'):
        create(repo, 'link-race-org', 'Link Race Org')
    assert not (repo / 'orgs/link-race-org').exists()
