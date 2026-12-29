"""Desktop provisioning tests with synthetic client registrations only."""

import json
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pipeline import workflow_access
from pipeline.drafter import StudioProvider
from pipeline.studio_providers import gemini, gemini_setup
from test_studio_connections import LocalCodex, catalog
from test_workflow_provider_api import add_org

COMMAND = "provider/gemini/setup"
CLIENT = {"installed": {
    "project_id": "synthetic-setup", "client_id": "public-demo.apps.googleusercontent.com",
    "client_secret": "fixture-only",
}}
REQUEST = {"consent": True, "client": CLIENT}


def test_owner_prompt_fails_closed_without_tk(monkeypatch):
    monkeypatch.setattr(gemini_setup, "_next_prompt", 0.0)
    monkeypatch.setitem(sys.modules, "tkinter", None)
    with pytest.raises(ValueError, match="REFUSE_GEMINI_DESKTOP"):
        gemini_setup._owner_approves("project", "client")


@pytest.mark.parametrize("action", ["Install", "Cancel", "timeout", "close"])
def test_native_prompt_needs_a_positive_choice_and_limits_repeats(monkeypatch, action):
    monkeypatch.setattr(gemini_setup, "_next_prompt", 0.0)
    native = MagicMock()
    window = native.Tk.return_value
    controls = {}

    def button(panel, *, text, command):
        controls[text] = command
        return MagicMock()

    native.ttk.Button.side_effect = button
    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace(Tk=native.Tk, ttk=native.ttk))

    def interact():
        controls["timeout"] = window.after.call_args.args[1]
        controls["close"] = window.protocol.call_args.args[1]
        controls[action]()

    window.mainloop.side_effect = interact
    assert gemini_setup._owner_approves("project", "client") is (action == "Install")
    window.after.assert_called_once_with(45_000, window.quit)
    window.destroy.assert_called_once_with()
    assert not gemini_setup._owner_approves("project", "client")
    native.Tk.assert_called_once_with()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    profile = home / ".reality-rode"
    monkeypatch.delenv(gemini._CLIENT_FILE_SETTING, raising=False)
    monkeypatch.setattr(gemini, "_profile_directory", lambda: profile)
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    monkeypatch.setattr(gemini, "_request", lambda *a, **kw: pytest.fail("setup must not contact Google"))
    monkeypatch.setattr(gemini_setup, "_owner_approves", lambda project, client_id: True)
    repo = tmp_path / "repo"
    repo.mkdir()
    add_org(repo, "other")
    worker = StudioProvider(repo, connection_factory=LocalCodex)
    yield worker, profile / "gemini-client.json"
    worker.close()


def test_browser_consent_cannot_replace_desktop_owner_approval(desktop, monkeypatch):
    worker, target = desktop
    prompts = []

    def decline(project, client_id):
        prompts.append((project, client_id))
        return False

    monkeypatch.setattr(gemini_setup, "_owner_approves", decline)
    for data in ({"client": CLIENT}, {**REQUEST, "approved": True}, {**REQUEST, "client": {}}):
        assert not worker.request("default", COMMAND, data)["ok"]
    assert not prompts
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_OWNER"
    assert prompts == [(CLIENT["installed"]["project_id"], CLIENT["installed"]["client_id"])]
    assert not target.parent.exists()


def test_desktop_prompt_does_not_allow_overwriting_a_racing_install(desktop, monkeypatch):
    worker, target = desktop

    def approve(project, client_id):
        target.parent.mkdir(mode=0o700)
        target.write_text("installed meanwhile")
        return True

    monkeypatch.setattr(gemini_setup, "_owner_approves", approve)
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_EXISTS"
    assert target.read_text() == "installed meanwhile"
    assert list(target.parent.iterdir()) == [target]


def test_install_once_updates_the_catalog_without_starting_login(desktop, capsys):
    worker, target = desktop
    assert not catalog(worker)["gemini"]["installed"]
    assert not target.parent.exists()
    result = worker.request("default", COMMAND, REQUEST)
    assert result == {"ok": True, "installed": True}
    assert json.loads(target.read_text()) == CLIENT
    if os.name != "nt":
        assert target.stat().st_mode & 0o077 == 0
    rows = catalog(worker)
    assert rows["gemini"]["installed"] and not rows["gemini"]["signed_in"]
    assert rows["codex-local"]["signed_in"]
    assert catalog(worker, "other")["gemini"]["installed"]
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_EXISTS"
    assert list(target.parent.iterdir()) == [target]
    assert all(value not in json.dumps(rows) for value in CLIENT["installed"].values())
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("change", [
    {"consent": False}, {"consent": 1}, {"consent": "true"}, {"path": "elsewhere.json"},
    {"client": {"web": CLIENT["installed"]}}, {"client": {"type": "service_account"}},
    {"client": {"installed": {**CLIENT["installed"], "access_token": "forbidden"}}},
    {"client": {"installed": {**CLIENT["installed"], "token_uri": "https://other.invalid"}}},
    {"client": {"installed": {**CLIENT["installed"], "client_id": "not-google"}}},
    {"client": {"installed": {**CLIENT["installed"], "client_secret": "a" * 18000}}},
])
def test_reject_unauthorized_or_unexpected_input_before_any_write(desktop, change):
    worker, target = desktop
    assert not worker.request("default", COMMAND, {**REQUEST, **change})["ok"]
    assert not target.parent.exists()


def test_requires_default_desktop_and_explicit_consent(desktop):
    worker, target = desktop
    assert worker.request("other", COMMAND, REQUEST)["error"] == "REFUSE_ORGANIZATION"
    assert worker.request("default", COMMAND, {"client": CLIENT})["error"] == "REFUSE_REQUEST"
    worker.generation.login_owner = "other"
    worker.generation.login_deadline = time.monotonic() + 120
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_LOGIN_PENDING"
    assert not target.parent.exists()


def test_managed_registration_precedes_personal_and_never_copies_or_exposes_it(desktop, monkeypatch, tmp_path):
    worker, target = desktop
    registration = tmp_path / "operator.json"
    registration.write_text(json.dumps(CLIENT))
    registration.chmod(0o600)
    monkeypatch.setenv(gemini._CLIENT_FILE_SETTING, str(registration))
    for org in ("default", "other"):
        row = catalog(worker, org)["gemini"]
        assert row["installed"] and row["client_managed"] and not row["signed_in"]
        assert all(value not in json.dumps(row) for value in (*CLIENT["installed"].values(), str(registration)))
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_MANAGED"
    assert not target.parent.exists()
    assert gemini._load_config().project == "synthetic-setup"
    assert worker.request("default", "provider/login/start", {"provider": "gemini"})["login_pending"]
    assert worker.request("default", "provider/login/cancel", {"provider": "gemini"})["ok"]
    assert not target.parent.exists()


@pytest.mark.parametrize("source", ["", "relative.json", "missing", "checkout", "linked", "web"])
def test_unsafe_or_broken_managed_client_cannot_fall_back_to_a_local_one(desktop, monkeypatch, tmp_path, source):
    worker, target = desktop
    assert worker.request("default", COMMAND, REQUEST)["ok"]
    config = tmp_path / "admin" / "cloud.json"
    config.parent.mkdir()
    if source == "checkout":
        (config.parent / ".git").mkdir()
        (config.parent / ".git/HEAD").touch()
        config.write_text(json.dumps(CLIENT))
        config.chmod(0o600)
    elif source == "linked":
        os.link(target, config)
    elif source == "web":
        config.write_text(json.dumps({"web": CLIENT["installed"]}))
        config.chmod(0o600)
    monkeypatch.setenv(gemini._CLIENT_FILE_SETTING, source if source in ("", "relative.json") else str(config))
    row = catalog(worker)["gemini"]
    assert row["client_managed"] and not row["installed"] and row["refusal"] == "REFUSE_GEMINI_CONFIG"
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_MANAGED"
    assert json.loads(target.read_text()) == CLIENT


def test_existing_file_is_never_replaced_even_if_malformed(desktop):
    worker, target = desktop
    target.parent.mkdir(mode=0o700)
    target.write_text("existing")
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_EXISTS"
    assert target.read_text() == "existing"
    assert list(target.parent.iterdir()) == [target]


def test_profile_in_checkout_is_never_created(desktop):
    worker, target = desktop
    (target.parent.parent / "org.yaml").touch()
    assert worker.request("default", COMMAND, REQUEST)["error"] == "REFUSE_GEMINI_INSTALL"
    assert not target.parent.exists()
