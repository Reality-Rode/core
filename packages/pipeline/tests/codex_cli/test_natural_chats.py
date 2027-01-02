"""Offline checks for the optional live runner."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from codex_rig import Codex, text
import natural_chats as chats


def rig_at(tmp_path):
    cli = os.environ.get("RR_CODEX_CLI") or shutil.which("codex")
    if not cli:
        pytest.skip("Codex unavailable")
    return Codex([cli], tmp_path.resolve() / "runner")


def test_resume_with_standin(tmp_path):
    rig = rig_at(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=rig.project, env=rig.environment, check=True)
    with rig.model(lambda request: [text("done" if "allow 1234abcd" in request.sent else "send allow 1234abcd")]) as (port, requests):
        session, replies, _ = chats.message(rig, "first turn", None, rig.offline(port), 60)
        code = chats.ALLOW.search(replies[-1])[0]
        resumed, replies, _ = chats.message(rig, code, session, rig.offline(port), 60)
    assert resumed == session and replies == ["done"] and "first turn" in requests[-1].sent


def test_studio_with_standin(tmp_path):
    rig = rig_at(tmp_path)
    chats.prepare(rig, Path(__file__).resolve().parents[4])
    result = dict(turns=[], codes=0, errors=[])
    with rig.model(lambda request: [text("done")]) as (port, requests):
        chats.play(rig, 1, result, rig.offline(port), 90)
    assert len(requests) >= 2 and result["turns"][0]["role"]
    assert result["turns"][0]["given"] == "role-organization-manager"
    assert result["errors"] == []


def test_auth_cleanup_and_confinement(tmp_path):
    rig = Codex([], tmp_path / "run")
    source = tmp_path / "sign-in"
    source.write_text('{"tokens":{"access_token":"dummy","refresh_token":"renews"}}')
    rig.environment.update(OPENAI_API_KEY="bad", CODEX_API_KEY="bad", OPENAI_BASE_URL="bad")
    copy = rig.home / ".codex/auth.json"
    with pytest.raises(KeyboardInterrupt):
        with chats.signed_in(rig, source):
            assert json.loads(copy.read_text())["tokens"] == {"access_token": "dummy", "refresh_token": ""}
            assert not {"OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"} & rig.environment.keys()
            raise KeyboardInterrupt
    assert source.exists() and not copy.exists()
    with pytest.raises(ValueError):
        chats.confined(rig.root, [rig.root / ".." / "outside"])


def test_every_string_in_the_report_is_redacted():
    turn = {"refusals": ["a token"], "refused_calls": [{"tool": ["Bash", {"command": "echo token"}], "reason": "token"}], "minutes": 1}
    assert "token" not in json.dumps(chats.redacted([turn], ["token"]))


def test_role_and_approval_regression(tmp_path, monkeypatch):
    rig = Codex([], tmp_path / "run")
    state = rig.root / "records/default/data/codex-sessions/thread/state.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"role": "role-qa-tester"}))
    messages = []

    def respond(rig, prompt, session, options, timeout):
        messages.append(prompt)
        if not session:
            reason = "Change role? Send allow 1234abcd"
            (rig.root / "hooks").write_text(json.dumps({"hookSpecificOutput": {
                "permissionDecision": "deny", "permissionDecisionReason": reason}}))
            return "thread", [reason], []
        return session, ["done"], ["Studio roles can change only on handoff or rework"] if prompt.startswith("allow") else []

    monkeypatch.setattr(chats, "message", respond)
    result = dict(turns=[], codes=0, errors=[])
    chats.play(rig, 1, result, [], 30)
    assert messages == [chats.CHATS[1][0], "allow 1234abcd", chats.CHATS[1][1]]
    assert result["codes"] == 1
    assert set(result["errors"]) == {"Expected role-organization-manager", "Unexpected approval", "Refused after approval"}
    assert "handoff" in result["turns"][1]["refusals"][0]


def test_folder_approval_and_timeout_recovery(tmp_path, monkeypatch):
    source = tmp_path / "sign-in"
    source.write_text('{"tokens":{"access_token":"dummy"}}')
    homes = []

    def setup(rig, checkout):
        homes.append(rig.home)
        state = rig.root / "records/default/data/codex-sessions/chat/state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"role": "role-ui-effects-artist"}))

    def respond(rig, prompt, session, options, timeout):
        if len(homes) == 1:
            raise subprocess.TimeoutExpired("codex", timeout)
        event = {"tool": ["Bash", {"command": "assign"}]}
        if session:
            event["phase"] = "PostToolUse"
            subprocess.run(["git", "init", "-q"], cwd=rig.project, env=rig.environment, check=True)
            (rig.project / "ui.py").write_text("bar")
        else:
            event["hookSpecificOutput"] = {"permissionDecision": "deny",
                                           "permissionDecisionReason": "Codex wants to edit files in src. Send allow 1234abcd"}
        (rig.root / "hooks").write_text(json.dumps(event))
        return "chat", ["done"], []

    monkeypatch.setattr(chats, "prepare", setup)
    monkeypatch.setattr(chats, "message", respond)
    monkeypatch.setattr(chats.sys, "argv", ["runner", "--checkout", ".", "--output", str(tmp_path),
                                           "--auth", str(source), "--chats", "3", "8"])
    assert chats.main() == 1
    failed, passed = json.loads((tmp_path / "chats.json").read_text())
    assert failed["errors"] == ["TimeoutExpired"]
    assert passed["passed"] and passed["codes"] == 1
    assert passed["turns"][1]["message"] == "allow 1234abcd"
    assert "?? ui.py" in passed["turns"][1]["changed_files"]
    [call] = passed["turns"][0]["refused_calls"]
    assert call["tool"] == ["Bash", {"command": "assign"}] and "edit files in src" in call["reason"]
    assert "PASS" in (tmp_path / "chats.md").read_text(encoding="utf-8")
    assert len(set(homes)) == 2 and not any(path.exists() for path in homes)


def test_artists_work_on_tickets_beside_the_delivery_steps(tmp_path):
    template = tmp_path / "game-dev-studio"
    shutil.copytree(Path(__file__).resolve().parents[4] / "templates/game-dev-studio", template)
    workflow = template / "knowledge/workflows/game-delivery.md"
    steps = chats.yaml.safe_load(workflow.read_text(encoding="utf-8").split("---")[1])["steps"]
    chats.artists(template)
    changed = chats.yaml.safe_load(workflow.read_text(encoding="utf-8").split("---")[1])
    assert changed["steps"] == steps
    assert changed["ticket_roles"] == {"role-3d-character-artist": ["assets/character/"],
                                       "role-3d-environment-artist": ["assets/environment/"]}


def test_reject_live_home_before_install(tmp_path):
    rig = Codex([], tmp_path / "run")
    rig.environment["APPDATA"] = str(tmp_path / "live")
    with pytest.raises(ValueError, match="outside"):
        chats.prepare(rig, tmp_path)
    assert not (rig.root / "engine").exists()
