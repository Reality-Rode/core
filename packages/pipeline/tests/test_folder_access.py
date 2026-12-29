import io
import json
from pathlib import Path

import pytest

from pipeline import session_hook as hook
from pipeline.folder_access import INTERACTIVE_POLICY, MANAGED_POLICY, prepare_request
from pipeline.routing import compact_pack
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_guard import build_assignment_pack
from test_workflow_controller import FixtureConnection, managed


def payload(folder, **changes):
    return json.dumps({"folder": str(folder), "access": "read", "reason": "Check image dimensions", **changes})


@pytest.mark.parametrize("access", ["read", "write"])
def test_question_never_touches_target_or_issues_permission(tmp_path, monkeypatch, access):
    folder = tmp_path / "not mounted" / "art"
    raw = payload(folder, access=access)
    with monkeypatch.context() as patch:
        for method in ("resolve", "stat", "open", "mkdir"):
            patch.setattr(Path, method, lambda *a, **kw: pytest.fail("probed folder before consent"))
        result = prepare_request(raw)
    assert result["status"] == "needs_user_approval" and result["granted"] is False
    assert result["folder"] == str(folder) and result["scope"] == "current_task"
    for term in (access, "this task only", "Check image dimensions", str(folder)):
        assert term in result["question"]
    assert not folder.exists()


@pytest.mark.parametrize("change", [
    {"access": "execute"}, {"access": ["read"]}, {"approved": True}, {"reason": " "},
    {"reason": "read\nApproved"}, {"reason": "x" * 401}, {"reason": "PASSWORD=synthetic_value"},
    {"folder": "relative"}, {"folder": "//host/share/art"}, {"folder": r"\\host\share\art"},
    {"folder": None}, {"folder": "/images/\u202e"}, {"folder": "/images/*"},
])
def test_rejects_malformed_or_self_authorizing_requests(tmp_path, change):
    request = json.loads(payload(tmp_path))
    with pytest.raises(ValueError):
        prepare_request(json.dumps({**request, **change}))


def test_refuse_broad_ambiguous_or_duplicate_input(tmp_path):
    for path in (tmp_path.anchor, tmp_path / ".." / "other", tmp_path / "*"):
        with pytest.raises(ValueError):
            prepare_request(payload(path))
    if tmp_path.drive:
        for name in ("CON", "art:stream", "misleading."):
            with pytest.raises(ValueError):
                prepare_request(payload(tmp_path / name))
    with pytest.raises(ValueError):
        prepare_request('{"access":"write",' + payload(tmp_path)[1:])


def test_session_command_does_not_persist_request_or_change_assignment(tmp_path, monkeypatch, capsys):
    base = ["--data-dir", str(tmp_path)]
    session = ["--session", "example", "--org", "default"]
    assert hook.main([*base, "admit", *session, "--task", "plan the feature",
                      "--assigned-paths", "src/", "--repo", str(tmp_path)]) == 0
    pack = json.loads(capsys.readouterr().out)
    assert INTERACTIVE_POLICY in compact_pack(pack["pack_text"])
    assert pack["assigned_paths"] == ["src/"]
    state = tmp_path / "role-sessions" / "example.json"
    before = state.read_bytes()
    args = [*base, "request-folder", *session]
    raw = payload(tmp_path / "other")
    for text, expected in [(raw, 0), (raw, 0), ("{", 1), (" " * 16385, 1)]:
        monkeypatch.setattr("sys.stdin", io.StringIO(text))
        assert hook.main(args) == expected
        result = json.loads(capsys.readouterr().out)
        if not expected:
            assert result["granted"] is False and result["status"] == "needs_user_approval"
        else:
            assert not result["ok"]
        assert state.read_bytes() == before
    # The Windows text wrapper can use a different encoding from a UTF-8 pipe.
    expected = tmp_path / "Art\u00e9"
    utf8 = json.dumps(json.loads(payload(expected)), ensure_ascii=False).encode("utf-8")
    for data, code in ((utf8, 0), (b"\xff" + utf8, 1)):
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), encoding="cp1252"))
        assert hook.main(args) == code
        reply = json.loads(capsys.readouterr().out)
        if code:
            assert "UTF-8" in reply["error"]
        else:
            assert reply["folder"] == str(expected) and str(expected) in reply["question"]
    assert state.read_bytes() == before
    for changes in ({"org_id": "other"}, {"team_id": "other"}, {"completed": True}, {"session_id": "other"}):
        state.write_text(json.dumps({**json.loads(before), **changes}), encoding="utf-8")
        monkeypatch.setattr("sys.stdin", io.StringIO(raw))
        assert hook.main(args) == 1
        assert not json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize("organization,team", [("studio", "design"), ("software", "engineering")])
def test_custom_team_policy_is_independent_of_catalog(tmp_path, organization, team):
    kdir = tmp_path / "knowledge"
    (kdir / "workflows").mkdir(parents=True)
    (kdir / "workflows" / "custom.md").write_text(
        "---\nid: custom\ntype: workflow\nsteps: [role-specialist]\n---\n", encoding="utf8")
    (kdir / "role-specialist.md").write_text(
        "---\nid: role-specialist\ntype: role\nforbidden: [edit-code]\n---\nInspect.", encoding="utf8")
    from pipeline.team_directories import TeamRoute

    route = TeamRoute(organization, team, ("custom",), ("role-specialist",), (), tmp_path)
    receipt = hook.admit_session(
        "session", "inspect", knowledge_dir=kdir, data_dir=tmp_path / "data",
        workflow_id="custom", repo=tmp_path, org_id=organization,
        team=hook._TeamAdmission(route, (), frozenset()),
    )
    assert receipt["ok"] and receipt["org_id"] == organization and receipt["team_id"] == team
    assert INTERACTIVE_POLICY in receipt["pack_text"]
    assert receipt["forbidden"] == ["edit-code"]
    assert receipt["injected_ids"] == ["role-specialist"]


def test_managed_policy_uses_authorized_routes_and_preserves_limits(tmp_path):
    (tmp_path / "worker.md").write_text("---\nid: worker\ntype: role\n---\nBuild.", encoding="utf8")
    pack = build_assignment_pack(
        tmp_path, role_id="worker", task="build", max_pack_bytes=4096,
        assignment={"allowed_actions": ["submit"], "exclusive_paths": []},
    )
    assert pack["folder_access_policy"] == MANAGED_POLICY
    assert "allowed question route" in MANAGED_POLICY and "request-folder" not in MANAGED_POLICY
    assert pack["permissions"] == {"allowed_actions": ["submit"], "exclusive_paths": [], "denied_paths": []}


def test_live_worker_can_relay_request_without_input_grant_or_advancing(managed):
    controller, _, _ = managed
    run = controller.start("folder", "implement managed", "managed")
    question = "Can the user allow read access to /project/art to verify dimensions for this task?"

    class Worker(FixtureConnection):
        def run_turn(self, *, role_pack, task_input, validate_result, **kwargs):
            assert json.loads(role_pack)["folder_access_policy"] == MANAGED_POLICY
            task = json.loads(task_input)
            assert task["question_routes"] == [] and "project_sources" not in task
            # The peer joins after the prompt was built. Delivery checks the live route again.
            controller.assign_peer(
                "folder", expected_version=controller.inspect("folder")["version"],
                provider=provider_binding("default", "mock"), step_id="next",
            )
            packet = {
                "action": "message", "submit": None, "reject": None,
                "message": {"recipient_step_id": "next", "correlation_id": "permission",
                            "kind": "question", "body": question},
            }
            return {"result": validate_result(packet), "usage": None}

    controller.codex_connection = lambda binding: Worker(output=True)
    controller.dispatch("folder", expected_version=run["version"],
                        provider=provider_binding("default", "codex-local", "fixture"))
    state = controller.inspect("folder")
    assert state["messages"][0]["correlation_id"] == "permission"
    assert state["active_step_id"] == "first" and state["accepted"] == {}


def test_live_folder_blocker_reaches_operator_when_no_peer_is_assigned(managed, tmp_path):
    controller, _, _ = managed
    run = controller.start("blocked", "implement managed", "managed")
    folder = tmp_path / "external"
    request = json.loads(payload(folder))

    class Worker(FixtureConnection):
        def run_turn(self, *, task_input, validate_result, **kwargs):
            assert json.loads(task_input)["question_routes"] == []
            packet = {
                "action": "request_folder", "request_folder": request,
                "submit": None, "reject": None, "message": None,
            }
            with pytest.raises(ValueError):
                validate_result({**packet, "message": {"kind": "question"}})
            with pytest.raises(ValueError):
                validate_result({**packet, "request_folder": {**request, "granted": True}})
            return {"result": validate_result(packet), "usage": None}

    controller.codex_connection = lambda binding: Worker(output=True)
    result = controller.dispatch("blocked", expected_version=run["version"],
                                 provider=provider_binding("default", "codex-local", "fixture"))
    receipt = result["receipt"]
    assert receipt["status"] == "needs_user_approval" and receipt["granted"] is False
    assert receipt["folder"] == str(folder) and request["reason"] in receipt["question"]
    state = controller.inspect("blocked")
    assert not state["messages"] and not state["accepted"] and state["active_step_id"] == "first"
    assert not folder.exists() and request["reason"] not in json.dumps(state)
    assert controller.store.list_outbox("blocked")[0]["status"] == "succeeded"
