from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from threading import Event

import pytest

from pipeline import authoring, operator_store, session_hook, session_management, team_directories
from pipeline.dashboard_export import load_sessions
from pipeline.org_context import resolve_org
from pipeline.orgs import create
from pipeline.run_management import RunRequestError, check_publication
from pipeline.session_management import manage_sessions, session_reference
from pipeline.watchdog_profiles import _summary as watchdog_summary
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_controller import provider_binding
from test_assignment_blockers import _write_definition
from test_workflow_access import _fixture


def _write(org, session_id, **fields):
    path = org.data_dir / "role-sessions" / f"{session_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "session_id": session_id, "org_id": org.org_id, "workflow_id": "legacy", "role_id": "role-first",
        "step": 1, "turn": 3, "completed": False, "task": "Private task", "handoff": "Private handoff",
        "last_outcome": "passed", "updated_at": "2026-01-01T00:00:00Z", **fields,
    }
    path.write_text(json.dumps(state), encoding="utf-8")
    return path, state


def _list(org, **kwargs):
    return manage_sessions(org, {"action": "list_sessions", **kwargs})["sessions"]


def _request(row, **kwargs):
    return {"action": "cancel_session", "reference": row["reference"], "expected_revision": row["revision"],
            "team_id": row["team_id"], "confirmed": True, **kwargs}


def test_owner_can_close_direct_session_and_keep_history(tmp_path, monkeypatch):
    monkeypatch.delenv("RR_WORKFLOW_OPERATOR_TOKEN", raising=False)
    org = resolve_org(tmp_path)
    assert _list(org) == []
    assert not org.data_dir.exists()
    path, original = _write(org, "stuck", team_id="one", watchdog={"verdict": "warn"})
    _write(org, "completed", team_id="one", completed=True)
    other, _ = _write(org, "another", team_id="two")
    before = other.read_bytes()
    row, = _list(org, team_id="one")
    assert row["session_id"] == "stuck" and row["can_cancel"]
    assert _list(org, team_id=None) == []
    assert "Private" not in json.dumps(row)
    request = _request(row)
    assert manage_sessions(org, request) == {"ok": True}
    after = json.loads(path.read_bytes())
    watchdog = watchdog_summary(after, {})
    assert watchdog["cancelled"] and not watchdog["completed"]
    assert watchdog["action"] == "Session closed in Studio."
    assert after.pop("cancelled") is True
    assert after.pop("cancelled_at") == after.pop("updated_at")
    assert after.pop("completed") is True
    original.pop("updated_at")
    original.pop("completed")
    assert after == original
    assert other.read_bytes() == before
    assert _list(org, team_id="one") == []
    with pytest.raises(RunRequestError, match="already ended"):
        manage_sessions(org, request)
    sessions = load_sessions([org.data_dir], [], ["role-zero", "role-first", "role-next"], org_id=org.org_id)
    history = next(item for item in sessions if item["session_id"] == "stuck")
    assert history["cancelled"] and not history["completed"]
    assert [step["status"] for step in history["steps"]] == ["done", "cancelled", "pending"]


def test_refuses_stale_confirmation_scope_and_linked_records(tmp_path):
    org = resolve_org(tmp_path)
    path, _ = _write(org, "stuck", team_id="one")
    row, = _list(org)
    with pytest.raises(RunRequestError, match="confirm"):
        manage_sessions(org, _request(row, confirmed=1))
    with pytest.raises(RunRequestError, match="unavailable"):
        manage_sessions(org, _request(row, team_id="two"))
    for foreign in (replace(org, org_id="different"), replace(org, target_repo_root=tmp_path / "different")):
        assert session_reference(foreign, "stuck", "one") != row["reference"]
        with pytest.raises(ValueError):
            manage_sessions(foreign, _request(row))
    _write(org, "stuck", team_id="one", turn=4)
    before = path.read_bytes()
    with pytest.raises(RunRequestError, match="changed"):
        manage_sessions(org, _request(row))
    row, = _list(org)
    hardlink = tmp_path / "alias.json"
    hardlink.hardlink_to(path)
    assert _list(org) == []
    with pytest.raises(RunRequestError, match="unavailable"):
        manage_sessions(org, _request(row))
    assert path.read_bytes() == before


def test_cannot_close_same_id_in_another_organization(tmp_path):
    create(tmp_path, "first", "First", template="empty")
    create(tmp_path, "second", "Second", template="empty")
    first, second = (resolve_org(tmp_path, name) for name in ("first", "second"))
    first_path, _ = _write(first, "same-id", team_id="one")
    second_path, _ = _write(second, "same-id", team_id="one")
    before = second_path.read_bytes()
    first_row, = _list(first)
    second_row, = _list(second)
    assert first_row["reference"] != second_row["reference"]
    with pytest.raises(RunRequestError, match="unavailable"):
        manage_sessions(second, _request(first_row))
    with pytest.raises(RunRequestError, match="changed"):
        manage_sessions(second, _request(second_row, expected_revision=first_row["revision"]))
    assert manage_sessions(first, _request(first_row))["ok"]
    assert json.loads(first_path.read_bytes())["cancelled"]
    assert second_path.read_bytes() == before


def test_in_flight_update_invalidates_an_earlier_close_request(tmp_path, monkeypatch):
    org = resolve_org(tmp_path)
    path, _ = _write(org, "stuck", workflow_id="feature-delivery")
    row, = _list(org)
    save_ready = Event()
    cancel_read = Event()
    release_save = Event()
    save_state = session_hook._save_state
    read_sessions = session_management._sessions

    def pause_save(*args, **kwargs):
        save_ready.set()
        assert release_save.wait(15)
        return save_state(*args, **kwargs)

    def observe_list(current):
        yield from read_sessions(current)
        cancel_read.set()

    monkeypatch.setattr(session_hook, "_save_state", pause_save)
    monkeypatch.setattr(session_management, "_sessions", observe_list)
    with ThreadPoolExecutor(max_workers=2) as executor:
        update = executor.submit(session_hook.watchdog_session, "stuck", data_dir=org.data_dir,
                                 telemetry={"context_tokens": 1000})
        try:
            assert save_ready.wait(15)
            cancel = executor.submit(manage_sessions, org, _request(row))
            assert cancel_read.wait(15)
        finally:
            release_save.set()
        assert update.result(timeout=15)["ok"]
        with pytest.raises(RunRequestError, match="changed"):
            cancel.result(timeout=15)
    assert not json.loads(path.read_bytes()).get("cancelled")


def test_route_revalidation_detects_a_new_nested_repo_assignment(tmp_path, monkeypatch):
    parent = tmp_path / "project"
    repo = parent / "child"
    first = team_directories.TeamRoute("default", "first", ("legacy",), ("role-first",), (), parent)
    routes = {parent: first, repo: first}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(team_directories, "match_team", lambda root, path: routes.get(path))
    route = session_hook._directory_route(tmp_path, repo)
    assert route == first
    team = session_hook._TeamAdmission(route, (), frozenset(), route_root=tmp_path, route_repo=repo)
    session_hook._verify_mutation_route(team)

    routes[repo] = replace(first, team_id="second", directory=repo)
    with pytest.raises(ValueError, match="Directory team changed"):
        session_hook._verify_mutation_route(team)


def test_publication_retries_record_replaced_during_dependency_lookup(tmp_path, monkeypatch):
    org = resolve_org(tmp_path)
    _write_definition(org, "workflow", "legacy", steps=["role-first"])
    path, state = _write(org, "stuck")
    stat = operator_store._stat
    calls = 0

    def replace_before_validation(entry, **kwargs):
        nonlocal calls
        if entry == path:
            calls += 1
            if calls == 2:
                authoring._atomic_write_text(path, json.dumps({**state, "turn": 4}))
        return stat(entry, **kwargs)

    monkeypatch.setattr(operator_store, "_stat", replace_before_validation)
    with pytest.raises(RunRequestError, match="affected sessions"):
        check_publication(org, {"kind": "workflow", "target_id": "legacy"}, "")
    assert calls >= 4


def test_publication_distinguishes_unreadable_sessions_and_owner_can_recover_others(tmp_path, monkeypatch):
    org = resolve_org(tmp_path)
    _write_definition(org, "workflow", "legacy", steps=["role-first"])
    blocked, _ = _write(org, "unreadable", workflow_id="other")
    _write(org, "recoverable")
    stat = operator_store._stat

    def deny_read(entry, **kwargs):
        if entry == blocked:
            raise PermissionError("private path details")
        return stat(entry, **kwargs)

    monkeypatch.setattr(operator_store, "_stat", deny_read)
    with pytest.raises(RunRequestError, match="Could not verify a direct session") as error:
        check_publication(org, {"kind": "workflow", "target_id": "legacy"}, "")
    assert "private path" not in str(error.value)
    row, = _list(org)
    assert row["session_id"] == "recoverable"
    assert manage_sessions(org, _request(row))["ok"]


def test_host_authorization_precedes_mutation(tmp_path, monkeypatch):
    org = resolve_org(tmp_path)
    path, _ = _write(org, "stuck")
    row, = _list(org)
    before = path.read_bytes()

    def refuse():
        raise ValueError("Live authoring requires the local Studio host")

    monkeypatch.setattr(authoring, "_require_host_authoring", refuse)
    with pytest.raises(ValueError, match="Studio host"):
        manage_sessions(org, _request(row))
    assert path.read_bytes() == before


def test_managed_runs_and_worker_sessions_cannot_use_legacy_controls(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    legacy, _ = _write(org, "managed-id")
    row, = _list(org)
    before = legacy.read_bytes()
    controller = WorkflowAccess(org).controller()
    controller.start("managed-id", "Work", "managed")
    dispatched = controller.dispatch("managed-id", expected_version=1, provider=provider_binding("default", "mock"))
    assignment = dispatched["assignment"]["session_id"]
    _write(org, assignment)
    _write(org, "managed-copy", workflow_run_id="managed-id")
    assert _list(org) == []
    with pytest.raises(RunRequestError, match="managed run"):
        manage_sessions(org, _request(row))
    assert legacy.read_bytes() == before
    assert controller.inspect("managed-id")["status"] == "running"


def test_closed_session_refuses_direct_mutators_and_completion(tmp_path, monkeypatch, capsys):
    org = resolve_org(tmp_path)
    path, _ = _write(org, "stuck", docs_only=True, assigned_paths=["docs/private.md"],
                     pack_text="Private role pack", last_git_check={"changed": ["docs/private.md"]})
    row, = _list(org)
    manage_sessions(org, _request(row))
    before = path.read_bytes()

    def forbid_hook(*args, **kwargs):
        pytest.fail("A cancelled session attempted to execute its completion hook")

    monkeypatch.setattr(session_hook, "_execute_completion_hook", forbid_hook)
    commands = [
        (session_hook.admit_session, ["New task"]), (session_hook.switch_session, ["role-first"]),
        (session_hook.handoff_session, ["Deliver"]), (session_hook.rework_session, ["Retry"]),
        (session_hook.record_session, [[]]), (session_hook.watchdog_session, []),
        (session_hook.run_completion_hook_session, []),
    ]
    for command, args in commands:
        result = command("stuck", *args, data_dir=org.data_dir)
        assert not result["ok"] and result["cancelled"] is True, command.__name__
    assert path.read_bytes() == before
    assert not (org.data_dir / "role-runs.jsonl").exists()
    expected = {"ok": True, "cancelled": True, "completed": False}
    assert session_hook.show_session("stuck", data_dir=org.data_dir) == expected
    monkeypatch.setattr(session_hook, "find_core_root", lambda: tmp_path)
    monkeypatch.setattr(session_hook, "_directory_route", lambda *args: None)
    assert session_hook.main(["show", "--org", org.org_id, "--session", "stuck"]) == 0
    assert json.loads(capsys.readouterr().out) == expected
