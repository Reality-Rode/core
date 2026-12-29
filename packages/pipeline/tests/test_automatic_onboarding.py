"""Studio onboarding against disposable checkouts and operator profiles only."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from pipeline import orgs, project_runtime, workflow_access
from pipeline.drafter import StudioProvider
from pipeline.team_directories import list_directories, match_team, save_directories
from pipeline.team_setup import SetupError, create_organization


ROOT = Path(__file__).resolve().parents[3]


def checkout(folder):
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Fixture"], check=True)
    return folder


def request(name, project, template=orgs.DEFAULT_TEMPLATE):
    return dict(id=name, name=name, template=template, target_repo=str(project), onboard_project=True)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    root = checkout(tmp_path / "engine")
    shutil.copytree(ROOT / "templates", root / "templates")
    shutil.copytree(ROOT / "shared", root / "shared")
    profile = tmp_path / "home" / ".reality-rode"
    profile.parent.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    return root, profile


@pytest.fixture
def fake_install(studio, monkeypatch):
    root, profile = studio
    installed = {}

    def install(org):
        key = project_runtime.runtime_key(org)
        return installed.setdefault(key, profile / "project-runtimes" / key / "bin" / "python")

    monkeypatch.setattr(project_runtime, "ensure_runtime", install)
    monkeypatch.setattr(project_runtime, "runtime_python", lambda org: installed.get(project_runtime.runtime_key(org)))
    return installed


def test_does_not_override_team_or_project_guidance(studio, fake_install, tmp_path):
    root, profile = studio
    game = checkout(tmp_path / "game")
    path = game / "AGENTS.md"
    notes = b"\xef\xbb\xbf# Local notes\r\nKeep original text"
    path.write_bytes(notes)
    first = create_organization(root, "default", request("one", game, orgs.GAME_STUDIO_TEMPLATE))
    assert first["onboarding"] == {"ready": True}
    content = path.read_bytes()
    assert content.startswith(notes) and content.count(b"RealityRode:begin") == 1
    assert b" -I -B -m pipeline.session_hook admit" in content and b"operator approval" in content
    assert str(profile).encode() not in content and str(root).encode() not in content
    conflict = create_organization(root, "default", request("two", game))
    assert conflict["ok"] and not conflict["onboarding"]["ready"]
    assert "Team directories" in conflict["onboarding"]["error"]
    assert path.read_bytes() == content and len(fake_install) == 1
    assert match_team(root, game).org_id == "one"
    nested = checkout(game / "nested")
    assert not create_organization(root, "default", request("three", nested))["onboarding"]["ready"]
    assert not (nested / "AGENTS.md").exists() and match_team(root, nested).org_id == "one"
    service = StudioProvider(root)
    for name, action in (("two", "update"), ("two", "remove"), ("three", "install")):
        foreign = service.request(name, "project/instructions", {"action": "preview"})["instructions"]
        refused = service.request(name, "project/instructions", dict(action=action, version=foreign["version"]))
        assert refused["error"] == "REFUSE_ROUTE"
    assert path.read_bytes() == content and not (nested / "AGENTS.md").exists()
    preview = service.request("one", "project/instructions", {"action": "preview"})["instructions"]
    assert preview["status"] == "current"
    assert service.request("one", "project/instructions", dict(action="remove", version=preview["version"]))["ok"]
    assert path.read_bytes() == notes


def test_setup_validation_and_stale_retry(studio, fake_install, tmp_path, monkeypatch):
    root, _ = studio
    project = checkout(tmp_path / "project")
    path = project / "AGENTS.md"
    with pytest.raises(SetupError):
        create_organization(root, "default", dict(id="empty", name="empty", template="empty", onboard_project=True))
    with pytest.raises(SetupError):
        create_organization(root, "default", {**request("bad", project), "onboard_project": 1})
    assert not fake_install and not path.exists()
    with monkeypatch.context() as scoped:
        def fail(org):
            raise ValueError("REFUSE_RUNTIME")

        scoped.setattr(project_runtime, "ensure_runtime", fail)
        result = create_organization(root, "default", request("app", project))
    assert result["ok"] and not result["onboarding"]["ready"] and "Python" in result["onboarding"]["error"]
    assert not path.exists() and match_team(root, project) is None
    service = StudioProvider(root)

    def issue(action, **payload):
        return service.request("app", "project/instructions", dict(action=action, **payload))

    old = issue("preview")["instructions"]
    assert not old["runtime"]["dedicated"]
    path.write_bytes(b"new instructions")
    assert issue("setup", version=old["version"])["error"] == "REFUSE_STALE"
    assert not fake_install and match_team(root, project) is None
    version = issue("preview")["instructions"]["version"]
    ready = issue("setup", version=version)["instructions"]
    assert ready["runtime"]["team_id"] == "engineering" and ready["runtime"]["dedicated"]
    assert not ready["runtime"]["python_path"] and ready["runtime"]["check_command"] in ready["block"]
    assert issue("install", version=version)["error"] == "REFUSE_STALE"
    assert path.read_bytes() == b"new instructions"
    again = issue("setup", version=ready["version"])["instructions"]
    assert again == ready and len(fake_install) == 1
    assert issue("install", version=ready["version"])["instructions"]["status"] == "current"
    assert path.read_bytes().startswith(b"new instructions")


def test_malformed_block_blocks_automatic_writes(studio, fake_install, tmp_path):
    root, _ = studio
    repo = checkout(tmp_path / "game")
    path = repo / "AGENTS.md"
    path.write_bytes(b"<!-- RealityRode:begin manually edited")
    result = create_organization(root, "default", request("app", repo))
    assert result["ok"] and not result["onboarding"]["ready"]
    assert not fake_install and match_team(root, repo) is None
    assert path.read_bytes() == b"<!-- RealityRode:begin manually edited"


def test_distinct_live_clients_for_both_starters(studio, tmp_path, monkeypatch):
    """Use a complete disposable Studio tree. Only profile discovery is redirected in each client."""
    root, profile = studio
    shutil.copyfile(ROOT / "pyproject.toml", root / "pyproject.toml")
    for package in project_runtime._PACKAGES:
        source = Path("packages") / package / "src"
        shutil.copytree(ROOT / source, root / source, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(project_runtime, "find_code_root", lambda: root)
    service = StudioProvider(root)
    interpreters = set()
    for name, starter, team in (
        ("app", orgs.DEFAULT_TEMPLATE, "engineering"),
        ("game", orgs.GAME_STUDIO_TEMPLATE, "game-dev-studio"),
    ):
        repo = checkout(tmp_path / f"{name} project")
        # A client must ignore both cwd imports and the invoking shell's Python configuration.
        (repo / "pipeline.py").write_text("raise RuntimeError('project import')\n")
        monkeypatch.setenv("PYTHONPATH", str(repo))
        result = create_organization(root, "default", request(name, repo, starter))
        assert result["onboarding"] == {"ready": True}, result
        current = service.request(name, "project/instructions", {"action": "preview"})["instructions"]
        runtime = current["runtime"]
        assert runtime["team_id"] == team and runtime["dedicated"]
        python = Path(runtime["python"])
        assert python.is_relative_to(profile) and python not in interpreters and python.is_file()
        interpreters.add(python)
        instructions = (repo / "AGENTS.md").read_text(encoding="utf-8")
        assert runtime["check_command"] in instructions and python.parent.parent.name in instructions
        assert "session_hook record" in instructions and current["status"] == "current"
        assert str(root) not in instructions and str(repo) not in instructions and str(profile) not in instructions
        subprocess.run([str(python), "-I", "-B", "-m", "pipeline.session_hook", "--help"],
                       cwd=repo, check=True, capture_output=True, timeout=30)
        script = (
            "import sys,runpy; from pathlib import Path; from pipeline import workflow_access; "
            "profile=Path(sys.argv.pop(1)); workflow_access._profile_directory=lambda:profile; "
            "runpy.run_module('pipeline.session_hook',run_name='__main__')"
        )

        def client(command, *args, expected_code=0):
            process = subprocess.run(
                [str(python), "-I", "-B", "-c", script, str(profile), command, "--session", "client-check", *args],
                cwd=repo, text=True, capture_output=True, timeout=60,
            )
            assert process.returncode == expected_code, (process.stdout, process.stderr)
            return json.loads(process.stdout)

        admission = client("admit", "--task", "Review requirements", "--provider", "openai", "--auto-role")
        assert admission["ok"] and (admission["org_id"], admission["team_id"]) == (name, team)
        recorded = client("record", "--actions", "read_file", "--outcome", "passed")
        assert recorded["compliant"] and recorded["org_id"] == name and recorded["team_id"] == team
        history = root / "orgs" / name / "data" / "role-runs.jsonl"
        assert json.loads(history.read_text(encoding="utf-8"))["id"] == recorded["id"]
        assert not (repo / "data").exists()

    # The game interpreter must not fall back to default or another organization
    # after the user clears or changes its folder mapping.
    save_directories(root, "game", dict(team_id="game-dev-studio", directories=[],
                                        version=list_directories(root, "game")["version"]))
    for reassigned in (False, True):
        if reassigned:
            save_directories(root, "app", dict(team_id="engineering", directories=[str(repo)],
                                                version=list_directories(root, "app")["version"]))
        refused = client("admit", "--auto-role", "--task", "Review requirements", expected_code=1)
        assert not refused["ok"] and "Team directories" in refused["error"]
    assert not (root / "data" / "role-sessions" / "client-check.json").exists()
