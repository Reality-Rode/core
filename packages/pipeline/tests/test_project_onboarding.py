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
    for option in ("--feature", "--new-feature", "--reviews", "--claude-session="):
        assert option in preview["block"]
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


def test_block_maps_each_host_to_its_provider(project):
    setup, issue, _ = project
    setup()
    block = issue()["instructions"]["block"]
    assert "<provider>" not in block
    assert "- Codex: `openai`" in block and "- Claude Code: `anthropic`" in block


@pytest.mark.parametrize("original", [
    b"# Mine", b"<details>\nMine\n</details>\n", b"<div>Mine</div>", b"\xef\xbb\xbf# Mine\r\n\r\n", "\u500b\u4eba\n".encode(), b"# Mine\r", b"`@AGENTS.md`\n",
])
def test_claude_import_is_offered_and_removal_restores_every_byte(project, original):
    setup, issue, path = project
    setup()
    claude = path.with_name("CLAUDE.md")
    claude.write_bytes(original)
    before = issue()["instructions"]
    assert before["claude"]["status"] == "absent" and "@AGENTS.md" in before["claude"]["block"]
    assert "Mine" not in str(before)
    # Nothing to import until AGENTS.md exists.
    assert issue("install-claude", version=before["claude"]["version"])["error"] == "REFUSE_STALE"
    installed = issue("install", version=before["version"])["instructions"]
    assert claude.read_bytes() == original
    done = issue("install-claude", version=installed["claude"]["version"])["instructions"]
    assert done["claude"]["status"] == "current" and done["status"] == "current"
    # Without a blank line first, Claude Code reads the import as part of preceding HTML.
    assert b"-->\n\n@AGENTS.md" in claude.read_bytes().replace(b"\r\n", b"\n")
    assert claude.read_bytes().startswith(original) and claude.read_bytes().count(b"RealityRode:begin") == 1
    assert issue("install-claude", version=done["claude"]["version"])["error"] == "REFUSE_STALE"
    agents = path.read_bytes()
    removed = issue("remove-claude", version=done["claude"]["version"])["instructions"]
    assert removed["claude"]["status"] == "absent"
    assert claude.read_bytes() == original and path.read_bytes() == agents


def test_claude_file_is_never_created(project):
    setup, issue, path = project
    setup()
    result = issue("install", version=issue()["instructions"]["version"])["instructions"]
    assert result["claude"] == {"status": "none"}
    assert issue("install-claude", version=result["version"])["error"] == "REFUSE_STALE"
    assert not path.with_name("CLAUDE.md").exists()


@pytest.mark.parametrize(("name", "content", "expected"), [
    ("CLAUDE.md", "", {"status": "none"}),
    ("CLAUDE.md", "See @AGENTS.md.", {"status": "imported"}),
    ("CLAUDE.md", "- @./AGENTS.md", {"status": "imported"}),
    ("CLAUDE.md", "```\n@AGENTS.md\n```", "absent"),
    ("CLAUDE.md", "<!-- @AGENTS.md -->\ntext", "absent"),
    ("CLAUDE.md", "mail me@AGENTS.md", "absent"),
    ("CLAUDE.md", "Example:\n\n    @AGENTS.md\n", "absent"),
    ("CLAUDE.md", "`` @AGENTS.md ``", "absent"),
    ("CLAUDE.md", "`code\n@AGENTS.md\nspan`", "absent"),
    ("CLAUDE.md", "<div>\n@AGENTS.md\n</div>\n", "absent"),
    ("CLAUDE.md", "<!--\n\n@AGENTS.md\n\n-->\n", "absent"),
    ("CLAUDE.md", "<pre>\n\n@AGENTS.md\n\n</pre>\n", "absent"),
    ("CLAUDE.md", "````\n```\n@AGENTS.md\n```\n````\n", "absent"),
    ("CLAUDE.md", "- item\n\n    ```\n@AGENTS.md\n    ```\n", "absent"),
    ("CLAUDE.md", "@AGENTS.md** x", "absent"),
    ("CLAUDE.md", "```\ncode\n```\n\n@AGENTS.md\n", {"status": "imported"}),
    ("CLAUDE.md", "[x]: @AGENTS.md", "absent"),
    ("CLAUDE.md", "# Mine\n```\nnever closed\n", {"status": "refused"}),
    ("CLAUDE.md", "<pre>\nnever closed\n", {"status": "refused"}),
    ("CLAUDE.md", "<pre>closed</pre>\n", "absent"),
    ("CLAUDE.md", "@AGENTS.md.bak and @docs/AGENTS.md", "absent"),
    (".claude/CLAUDE.md", "text", {"status": "manual", "file": ".claude/CLAUDE.md", "line": "@../AGENTS.md"}),
    (".claude/CLAUDE.md", "@../AGENTS.md", {"status": "imported"}),
    ("CLAUDE.local.md", "text", {"status": "manual", "file": "CLAUDE.local.md", "line": "@AGENTS.md"}),
])
def test_claude_state_matches_what_claude_code_loads(project, name, content, expected):
    setup, issue, path = project
    setup()
    file = path.parent / name
    file.parent.mkdir(exist_ok=True)
    file.write_text(content, encoding="utf-8")
    state = issue()["instructions"]["claude"]
    assert (state["status"] if isinstance(expected, str) else state) == expected
    assert file.read_text(encoding="utf-8") == content


def test_edited_or_linked_claude_block_is_refused(project, tmp_path):
    setup, issue, path = project
    setup()
    claude = path.with_name("CLAUDE.md")
    claude.write_bytes(b"# Mine\n")
    result = issue("install", version=issue()["instructions"]["version"])["instructions"]
    result = issue("install-claude", version=result["claude"]["version"])["instructions"]
    edited = claude.read_bytes().replace(b"@AGENTS.md", b"@OTHER.md")
    claude.write_bytes(edited)
    # The AGENTS.md preview still works while the other file needs attention.
    state = issue()["instructions"]
    assert state["status"] == "current" and state["claude"] == {"status": "refused"}
    for action in ("update-claude", "remove-claude"):
        assert issue(action, version=result["claude"]["version"])["error"] == "REFUSE_INSTRUCTIONS"
    assert claude.read_bytes() == edited
    claude.write_bytes(b"# Mine\n")
    os.link(claude, tmp_path / "other")
    assert issue()["instructions"]["claude"] == {"status": "refused"}


def test_claude_import_refuses_a_stale_preview(project):
    setup, issue, path = project
    setup()
    claude = path.with_name("CLAUDE.md")
    claude.write_bytes(b"# Mine\n")
    result = issue("install", version=issue()["instructions"]["version"])["instructions"]
    claude.write_bytes(b"# Changed\n")
    assert issue("install-claude", version=result["claude"]["version"])["error"] == "REFUSE_STALE"
    assert issue("install-claude", version=result["version"])["error"] == "REFUSE_STALE"
    assert claude.read_bytes() == b"# Changed\n"


def test_claude_code_skill_matches_its_source():
    folder = "skills/realityrode-workflow/SKILL.md"
    assert (ROOT / ".claude" / folder).read_bytes() == (ROOT / ".agents" / folder).read_bytes()


def test_import_without_agents_file_is_reported_and_can_be_removed(project):
    setup, issue, path = project
    setup()
    claude = path.with_name("CLAUDE.md")
    claude.write_bytes(b"# Mine\n")
    result = issue("install", version=issue()["instructions"]["version"])["instructions"]
    result = issue("install-claude", version=result["claude"]["version"])["instructions"]
    result = issue("remove", version=result["version"])["instructions"]
    assert not path.exists() and result["claude"]["status"] == "dangling"
    result = issue("remove-claude", version=result["claude"]["version"])["instructions"]
    assert result["claude"]["status"] == "absent" and claude.read_bytes() == b"# Mine\n"


def test_import_can_be_removed_after_an_unclosed_fence_appears(project):
    setup, issue, path = project
    setup()
    claude = path.with_name("CLAUDE.md")
    claude.write_bytes(b"# Mine\n")
    result = issue("install", version=issue()["instructions"]["version"])["instructions"]
    issue("install-claude", version=result["claude"]["version"])
    claude.write_bytes(b"```\n" + claude.read_bytes())
    assert issue()["instructions"]["claude"] == {"status": "refused"}
    org = project_onboarding.resolve_org(path.parent.parent / "engine", "sample")
    version = project_onboarding._claude_edit(org)[2]["version"]
    assert issue("remove-claude", version=version)["ok"]
    assert claude.read_bytes() == b"```\n# Mine\n"
