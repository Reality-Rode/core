import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pipeline import orgs, project_onboarding
from pipeline.drafter import StudioProvider
from pipeline.team_setup import create_organization


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    engine = tmp_path / "engine"
    (engine / "packages/pipeline/src/pipeline").mkdir(parents=True)
    (engine / "pyproject.toml").touch()
    subprocess.run(["git", "init", "-q", str(engine)], check=True)
    subprocess.run(["git", "-C", str(engine), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Fixture"], check=True)
    target = tmp_path / "local project"
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    service = StudioProvider(engine)

    def setup(name="sample", starter=orgs.DEFAULT_TEMPLATE, repository=target):
        template = engine / "templates" / starter
        if not template.exists():
            shutil.copytree(ROOT / "templates" / starter, template)
        create_organization(engine, "default", {
            "name": name, "id": name, "template": starter,
            **({"target_repo": str(repository)} if repository else {}),
        })

    def issue(action="preview", name="sample", **extra):
        return service.request(name, "project/instructions", {"action": action, **extra})

    return setup, issue, target / "AGENTS.md"


@pytest.mark.parametrize("starter", orgs.STARTER_TEMPLATES)
def test_starter_explicit_preview_install_remove(project, starter):
    setup, issue, path = project
    setup(starter=starter)
    response = issue()
    assert response["ok"], response
    preview = response["instructions"]
    assert not path.exists() and not preview["exists"]
    assert preview["status"] == "absent" and preview["target"] == str(path.parent)
    assert preview["runtime"]["python"] == sys.executable
    assert "pipeline" in preview["runtime"]["python_path"]
    assert preview["runtime"]["python_path"] not in preview["block"]
    assert sys.executable not in preview["block"]
    assert "session_hook admit" in preview["block"] and "session_hook record" in preview["block"]
    assert "REFUSE_MANAGED" in preview["block"] and "do not record" in preview["block"]
    assert "workflow preview" in preview["block"] and "workflow start" in preview["block"]
    assert "operator approval" in preview["block"] and str(path.parent) not in preview["block"]
    result = issue("install", version=preview["version"])["instructions"]
    assert result["status"] == "current" and path.read_bytes() == preview["block"].encode()
    assert issue("install", version=preview["version"])["error"] == "REFUSE_STALE"
    assert issue("remove", version=result["version"])["instructions"]["status"] == "absent"
    assert not path.exists()


@pytest.mark.parametrize("original", [
    b"", b"existing private text", b"\xef\xbb\xbf# Personal\r\n\r\n", "個人\n".encode(), b"# Project\r",
])
def test_update_preserves_local_bytes_and_never_returns_personal_text(project, original, monkeypatch):
    setup, issue, path = project
    setup()
    path.write_bytes(original)
    preview = issue()["instructions"]
    assert "existing private text" not in str(preview)
    assert issue("install", version=preview["version"])["ok"]
    assert path.read_bytes().startswith(original)
    monkeypatch.setattr(project_onboarding, "_VERSION", 2)
    update = issue()["instructions"]
    assert update["status"] == "outdated"
    current = issue("update", version=update["version"])["instructions"]
    assert current["status"] == "current"
    assert path.read_bytes().count(b"RealityRode:begin") == 1
    assert issue("remove", version=current["version"])["ok"]
    assert path.read_bytes() == original


def test_preserve_appended_notes_and_refuse_edited_or_duplicate_markers(project):
    setup, issue, path = project
    setup()
    block = issue()["instructions"]["block"].encode()
    path.write_bytes(block + b"# Local notes")
    preview = issue()["instructions"]
    assert issue("remove", version=preview["version"])["ok"]
    assert path.read_bytes() == b"# Local notes"
    for bad in (block + block, block[:-12], block.replace(b"RealityRode project", b"My project"),
                b"<!-- RealityRode:end -->", b"\xff", b"a\x00b", b"x" * (1024 * 1024 + 1)):
        path.write_bytes(bad)
        assert issue()["error"] == "REFUSE_INSTRUCTIONS"
        assert path.read_bytes() == bad


def test_scope_and_stale_edits(project, tmp_path):
    setup, issue, path = project
    setup()
    setup("second")
    setup("untargeted", repository=None)
    assert issue(name="default")["error"] == "REFUSE_TARGET"
    assert issue(name="untargeted")["error"] == "REFUSE_TARGET"
    assert issue(path=str(tmp_path))["error"] == "REFUSE_REQUEST"
    assert issue("install")["error"] == "REFUSE_REQUEST"
    version = issue()["instructions"]["version"]
    assert issue("install", name="second", version=version)["error"] == "REFUSE_STALE"
    path.write_text("concurrent edits", encoding="utf-8")
    assert issue("install", version=version)["error"] == "REFUSE_STALE"
    assert path.read_bytes() == b"concurrent edits"
    other = tmp_path / "other"
    os.link(path, other)
    assert issue()["error"] == "REFUSE_INSTRUCTIONS"
    assert other.read_bytes() == b"concurrent edits"


def test_instructions_refuse_directory_and_checkout_without_git(project):
    setup, issue, path = project
    setup()
    path.mkdir()
    assert issue()["error"] == "REFUSE_INSTRUCTIONS"
    (path.parent / ".git").rename(path.parent / "disconnected")
    assert issue()["error"] == "REFUSE_TARGET"


def test_preserves_restricted_file_permissions(project):
    setup, issue, path = project
    setup()
    if os.name == "nt":
        # A collaborator inherits read access from the checkout. A separate
        # explicit deny on the original must survive installation as well.
        subprocess.run(["icacls.exe", str(path.parent), "/grant", "*S-1-5-32-545:(OI)(CI)R"],
                       capture_output=True, check=True, timeout=10)
    path.write_bytes(b"Project-specific instructions")
    if os.name == "nt":
        subprocess.run(["icacls.exe", str(path), "/deny", "*S-1-5-32-546:RX"],
                       capture_output=True, check=True, timeout=10)

        def permissions():
            return subprocess.check_output(["icacls.exe", str(path)], timeout=10)
    else:
        path.chmod(0o640)

        def permissions():
            return path.stat().st_mode

    expected = permissions()
    preview = issue()["instructions"]
    installed = issue("install", version=preview["version"])
    assert installed["ok"], installed
    assert permissions() == expected
    assert issue("remove", version=installed["instructions"]["version"])["ok"]
    assert permissions() == expected
    assert path.read_bytes() == b"Project-specific instructions"


def test_unsafe_staging_never_receives_existing_content(project, monkeypatch):
    setup, issue, path = project
    setup()
    path.write_bytes(b"Personal notes")
    original = project_onboarding._stat
    checked = []

    def reject_staged_file(candidate, **kwargs):
        if candidate.name == "instructions" and kwargs.get("private"):
            checked.append(candidate.stat().st_size)
            raise ValueError("unsafe permissions")
        return original(candidate, **kwargs)

    monkeypatch.setattr(project_onboarding, "_stat", reject_staged_file)
    assert issue("install", version=issue()["instructions"]["version"])["error"] == "REFUSE_INSTRUCTIONS"
    assert checked == [0]
    assert path.read_bytes() == b"Personal notes"
    assert not list(path.parent.glob(".rr-instructions-*"))
