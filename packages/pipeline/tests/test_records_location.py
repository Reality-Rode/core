"""Records kept outside the checkout. Every record and folder here is synthetic."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from pipeline import claude_hook, dashboard_export, experiment_registry, session_hook, usage
from pipeline.authoring import PACK_JOURNAL, require_complete_library
from pipeline.org_context import resolve_org
from pipeline.orgs import create, list_orgs
from pipeline.records_location import MARKER, POINTER, TOOL, RecordsLocationError, orgs_root, record_root

HOME_ID = "a" * 32


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def point(root: Path, home: Path, **changes) -> None:
    write(root / POINTER, json.dumps({"tool": TOOL, "schema": 1, "id": HOME_ID, "home": str(home), **changes}))


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout"
    write(root / "knowledge" / "roles" / "role-tester.md", "role")
    write(root / "data" / "role-sessions" / "old.json", "{}")
    write(root / "orgs" / "old" / "org.yaml", "id: old\nname: Old\n")
    return root


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "live records" / "home"
    write(folder / MARKER, json.dumps({"tool": TOOL, "schema": 1, "id": HOME_ID}))
    (folder / "default" / "data").mkdir(parents=True)
    write(folder / "orgs" / "alpha" / "org.yaml", "id: alpha\nname: Alpha\n")
    return folder


def test_records_stay_in_the_checkout_by_default(checkout):
    assert record_root(checkout) == checkout and orgs_root(checkout) == checkout / "orgs"
    assert resolve_org(checkout).data_dir == checkout / "data"


def test_an_opted_in_checkout_uses_only_the_new_location(checkout, home):
    point(checkout, home)
    default = resolve_org(checkout)
    assert default.data_dir == home / "default" / "data"
    assert default.org_root == checkout and default.knowledge_dir == checkout / "knowledge"
    alpha = resolve_org(checkout, "alpha")
    assert (alpha.org_root, alpha.data_dir) == (home / "orgs" / "alpha", home / "orgs" / "alpha" / "data")
    assert [item["id"] for item in list_orgs(checkout)] == ["default", "alpha"]
    with pytest.raises(ValueError):
        resolve_org(checkout, "old")
    assert dashboard_export.discover_data_dirs(checkout) == [home / "default" / "data"]


def test_other_worktrees_do_not_join(checkout, home, tmp_path):
    point(checkout, home)
    other = tmp_path / "other"
    (other / "data").mkdir(parents=True)
    assert resolve_org(other).data_dir == other / "data"


@pytest.mark.parametrize("problem", ["missing", "other-id", "no-marker", "damaged", "relative"])
def test_an_unusable_location_stops_without_creating_records(checkout, home, tmp_path, problem):
    point(checkout, home)
    if problem == "missing":
        home.rename(tmp_path / "unplugged")
    elif problem == "other-id":
        point(checkout, home, id="b" * 32)
    elif problem == "no-marker":
        (home / MARKER).unlink()
    elif problem == "damaged":
        write(checkout / POINTER, "{")
    else:
        point(checkout, Path("relative"))
    for read in (resolve_org, dashboard_export.discover_data_dirs, record_root, orgs_root):
        with pytest.raises(RecordsLocationError):
            read(checkout)
    if problem == "missing":
        assert not home.exists()


def test_an_organization_cannot_redirect_its_own_records(checkout, home, tmp_path):
    point(checkout, home)
    point(home / "orgs" / "alpha", tmp_path)
    assert record_root(home / "orgs" / "alpha") == home / "orgs" / "alpha"
    assert resolve_org(checkout, "alpha").data_dir == home / "orgs" / "alpha" / "data"


def test_a_link_cannot_stand_in_for_the_records_folder(checkout, home, tmp_path):
    link = tmp_path / "link"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(home)], check=True, capture_output=True)
    else:
        link.symlink_to(home, target_is_directory=True)
    point(checkout, link)
    with pytest.raises(RecordsLocationError):
        resolve_org(checkout)


def test_harness_writers_and_readers_agree(checkout, home, monkeypatch):
    point(checkout, home)
    data = home / "default" / "data"
    monkeypatch.setattr(session_hook, "find_core_root", lambda: checkout)
    monkeypatch.setattr(claude_hook, "find_code_root", lambda: checkout)
    monkeypatch.setattr(experiment_registry, "resolve_primary_checkout", lambda _=None: checkout)
    assert session_hook._resolve_session_data_dir() == data
    arguments = type("Arguments", (), {"org": None, "data_dir": None, "knowledge_dir": None, "launcher": None})
    assert claude_hook.Adapter(arguments).data == data
    assert experiment_registry.resolve_experiments_dir(checkout) == data / "experiments"
    write(data / PACK_JOURNAL, "{}")
    with pytest.raises(ValueError, match="Pack import pending"):
        require_complete_library(checkout / "knowledge")
    before = sorted(path for path in (checkout / "data").rglob("*"))
    usage.collect(checkout, org_id="default")
    assert sorted(path for path in (checkout / "data").rglob("*")) == before


def test_new_organizations_are_created_in_the_new_location(checkout, home):
    point(checkout, home)
    create(checkout, "gamma", "Gamma", template="empty")
    assert (home / "orgs" / "gamma" / "org.yaml").is_file()
    assert not (checkout / "orgs" / "gamma").exists()
