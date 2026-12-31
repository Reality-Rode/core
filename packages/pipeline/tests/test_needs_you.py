from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

import pytest

from pipeline import authoring, needs_you, project_board, session_hook as hook, workflow_engine
from pipeline.org_context import resolve_org
from pipeline.run_management import STORE_FILENAME, manage_runs
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_controller import provider_binding
from test_project_board import _by_name, _many_sessions, _org, _save, _session, _slow_reads, root  # noqa: F401
from test_workflow_access import _fixture

KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"
STOPPED = "2026-01-02T09:00:00Z"


def _stop(data, sid, at=STOPPED, watchdog=None, **extra):
    decision = {"role_id": "role-maker", "workflow_id": "delivery", "verdict": "reset_or_compact",
                "reason": "context tokens reached reset limit (150000)", "context_tokens": 160_000,
                "token_warn": 100_000, "token_limit": 150_000, "updated_at": at}
    return _session(data, sid, watchdog={"reset_required": True, "updated_at": "2026-01-05T00:00:00Z",
                                         "intervention": decision, **(watchdog or {})}, **extra)


def _propose(knowledge, pid, **extra):
    path = knowledge / "proposals" / pid / "proposal.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": pid, "status": "staged", "kind": "policy", "target_id": "policy-x",
                                "summary": f"Summary {pid}", "created_at": "2026-01-01T00:00:00Z",
                                "updated_at": "2026-01-09T00:00:00Z", **extra}), encoding="utf-8")
    return path


def _needs(source, org_id="default"):
    org = source if hasattr(source, "data_dir") else _org(source, org_id)
    return project_board.Board(org).reply({"kind": "needs"})


def _files(folder):
    return {str(path): (path.stat().st_mtime_ns, path.read_bytes()) for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def managed(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    controller = WorkflowAccess(org).controller()
    controller.start("one", "Private description for this task", "managed")
    monkeypatch.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
    return org, controller


def _dispatch(org, controller, monkeypatch):
    with monkeypatch.context() as operator:
        operator.setenv("RR_WORKFLOW_OPERATOR_TOKEN", "a1" * 32)
        return controller.dispatch("one", expected_version=1, provider=provider_binding(org.org_id, "mock"))


def test_a_real_stop_appears_and_clears_when_acknowledged(root):
    options = dict(knowledge_dir=KNOWLEDGE, data_dir=root / "data")
    assert hook.admit_session("job", "plan an asset", **options)["ok"]
    assert _needs(root)["items"] == []
    hook.record_session("job", ["read"], tokens=205_000, no_git_check=True, **options)
    item, = _needs(root)["items"]
    state = json.loads((root / "data" / "role-sessions" / "job.json").read_text(encoding="utf-8"))
    assert (item["kind"], item["session_id"], item["verdict"]) == ("stop", "job", "reset_or_compact")
    # Dismissals in the shield are kept under the recorded time, so it has to match exactly.
    assert item["updated_at"] == state["watchdog"]["intervention"]["updated_at"]
    assert item["since"] == project_board._time(item["updated_at"])
    hook.watchdog_session("job", telemetry={"context_tokens": 250}, **options)
    assert _needs(root)["items"][0]["since"] == item["since"]
    hook.watchdog_session("job", ack_reset=True, **options)
    assert _needs(root)["items"] == []


def test_only_current_stops_of_this_organization_are_listed(root):
    data = root / "data"
    _stop(data, "stopped")
    _stop(data, "old-format", watchdog={"intervention": None, "verdict": "reset_or_compact"})
    _session(data, "quiet", at="2025-01-01T00:00:00Z")
    _session(data, "warned", watchdog={"intervention": {"verdict": "warn", "updated_at": STOPPED}})
    _stop(data, "done", completed=True)
    _stop(data, "closed", completed=True, cancelled=True)
    _stop(data, "foreign", org="studio")
    _stop(_org(root, "studio").data_dir, "theirs", org="studio")
    reply = _needs(root)
    assert [(item["session_id"], item["since"]) for item in reply["items"]] == [
        ("stopped", "2026-01-02T09:00:00.000000Z"), ("old-format", None)]
    assert reply["unavailable"] == [] and reply["ok"] is True
    assert [item["session_id"] for item in _needs(root, "studio")["items"]] == ["theirs"]


def test_stops_link_to_the_feature_after_moves_and_merges(root):
    data = root / "data"
    _stop(data, "a", workflow_run_id="a")
    _stop(data, "loose")
    _session(data, "b", workflow_run_id="b")
    _session(data, "c", workflow_run_id="c")

    def linked():
        return {item["session_id"]: item["feature"] for item in _needs(root)["items"]}

    def features():
        return _by_name(project_board.Board(_org(root)).reply({"kind": "index"}))

    assert linked() == {"a": {"id": features()["Task a"]["id"], "name": "Task a"}, "loose": None}
    _save(root, "merge", feature_id=features()["Task a"]["id"], into=features()["Task b"]["id"])
    _save(root, "move", items=[project_board._id("i-", "session:loose")], feature_id=features()["Task c"]["id"])
    found = linked()
    assert (found["a"]["id"], found["loose"]["id"]) == (features()["Task b"]["id"], features()["Task c"]["id"])


def test_longest_wait_first_and_unknown_last(root):
    _stop(root / "data", "middle", at="2026-01-02T00:00:00+00:00")
    _stop(root / "data", "unknown", at=None)
    _stop(root / "data", "newest", at="2026-01-03T00:00:00Z")
    _propose(root / "knowledge", "oldest")
    assert [item.get("session_id", item["kind"]) for item in _needs(root)["items"]] == [
        "proposal", "middle", "newest", "unknown"]


def test_staged_proposals_appear_until_decided(root):
    _propose(root / "knowledge", "prop-a")
    _propose(root / "knowledge", "prop-done", status="promoted")
    board = project_board.Board(_org(root))
    item, = board.reply({"kind": "needs"})["items"]
    assert (item["proposal_id"], item["title"], item["since"], item["feature"]) == (
        "prop-a", "Summary prop-a", "2026-01-01T00:00:00.000000Z", None)
    _propose(root / "knowledge", "prop-a", status="discarded")
    assert board.reply({"kind": "needs"})["items"] == []


def test_paused_run_is_listed_without_an_operator_and_clears_when_cancelled(managed, monkeypatch):
    org, controller = managed
    assert _needs(org)["items"] == []
    workflow_engine.revoke_run(controller.store, run_id="one", expected_version=1, reason="Private reason")
    before = _files(org.data_dir)
    reply = _needs(org)
    item, = reply["items"]
    revoked = controller.store.list_events("one")[-1]["timestamp"]
    assert (item["kind"], item["run_id"], item["reference"], item["status"], item["since"]) == (
        "run", "one", "one", "paused", project_board._time(revoked))
    assert item["feature"]["id"] == project_board._feature_of_run("one")
    assert "Private" not in json.dumps(reply) and reply["unavailable"] == []
    assert _files(org.data_dir) == before
    monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", "a1" * 32)
    manage_runs(org, {"action": "cancel", "run_id": "one", "expected_version": 2})
    assert _needs(org)["items"] == []


def test_a_changed_workflow_is_listed_without_revoking_the_run(managed):
    org, controller = managed
    before = controller.inspect("one")
    with (org.knowledge_dir / "role-first.md").open("a", encoding="utf-8") as role:
        role.write("Updated guidance.")
    item, = _needs(org)["items"]
    assert (item["status"], item["since"]) == ("ready", None) and "changed" in item["reason"]
    assert controller.inspect("one") == before


def test_a_working_run_waits_only_after_its_assignment_expires(managed, monkeypatch):
    org, controller = managed
    issued = _dispatch(org, controller, monkeypatch)["assignment"]
    board = project_board.Board(org)
    assert board.reply({"kind": "needs"})["items"] == []

    deadline = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    real = needs_you.read_assignment
    with controller.store.transaction() as db:
        db.execute("UPDATE assignments SET snapshot=json_set(snapshot,'$.deadline',?) WHERE assignment_id=?",
                   (deadline, issued["assignment_id"]))
        assert real(db, issued["assignment_id"])["deadline"] == deadline
    item, = board.reply({"kind": "needs"})["items"]
    assert (item["status"], item["since"]) == ("running", project_board._time(deadline))


def test_time_alone_is_noticed_within_the_refresh_interval(root, monkeypatch):
    now, reads = [0.0], []
    monkeypatch.setattr(needs_you.time, "monotonic", lambda: now[0])
    source = needs_you.Source(lambda org: "same", lambda org: (reads.append(1), ([], True))[1])
    for at, expected in ((0, 1), (29, 1), (30, 2)):
        now[0] = at
        source.rows(None)
        assert len(reads) == expected


def test_a_run_that_cannot_be_verified_is_reported_not_listed(managed, tmp_path):
    org, _ = managed
    (tmp_path / "workflow-access.json").unlink()
    reply = _needs(org)
    assert (reply["items"], reply["unavailable"]) == ([], ["runs"])


def test_unreadable_sources_are_named_and_hide_nothing_else(root):
    data, knowledge = root / "data", root / "knowledge"
    _stop(data, "stopped")
    _propose(knowledge, "fine")
    (data / STORE_FILENAME).write_text("not a database", encoding="utf-8")
    broken = _propose(knowledge, "broken")
    broken.write_text("{", encoding="utf-8")
    reply = _needs(root)
    assert {item["kind"] for item in reply["items"]} == {"stop", "proposal"}
    assert reply["unavailable"] == ["runs", "proposals"]

    half = data / "role-sessions" / "half.json"
    half.write_text("{", encoding="utf-8")
    board = project_board.Board(_org(root), write_cache=True)
    for _ in range(5):
        assert "stops" in board.reply({"kind": "needs"})["unavailable"]
    assert "stops" in _needs(root)["unavailable"], "a reload from the cache must not forget it"
    half.unlink()
    assert "stops" not in _needs(root)["unavailable"]


def test_polling_writes_nothing_and_reports_unchanged(root):
    _stop(root / "data", "stopped")
    _propose(root / "knowledge", "prop-a")
    before = _files(root)
    board = project_board.Board(_org(root))
    version = board.reply({"kind": "needs"})["version"]
    assert board.reply({"kind": "needs", "version": version}) == {"unchanged": True}
    assert _files(root) == before
    _propose(root / "knowledge", "prop-b")
    assert len(board.reply({"kind": "needs", "version": version})["items"]) == 3


def test_no_reply_contains_a_local_path_or_secret(root, tmp_path):
    secret = "sk-" + "a1B2" * 12
    private = f"see {tmp_path / 'private' / 'x.txt'} and /home/someone/x with {secret}"
    decision = {"verdict": "reset_or_compact", "reason": private, "role_id": private, "workflow_id": private,
                "updated_at": private}
    _stop(root / "data", "s", watchdog={"intervention": decision}, task=private, team_id=private)
    _propose(root / "knowledge", "p", summary=private, kind=private, target_id=private, created_at=private)
    reply = _needs(root)
    text = json.dumps(reply)
    assert len(reply["items"]) == 2
    for hidden in (secret, "someone", "x.txt", json.dumps(str(tmp_path))[1:-1]):
        assert hidden not in text

    # A cache changed by hand must not bring it back.
    project_board.Board(_org(root), write_cache=True).reply({"kind": "needs"})
    cache = root / "data" / "project-board" / "index-cache.json"
    saved = json.loads(cache.read_text(encoding="utf-8"))
    for _mtime, _size, facts in saved["files"].values():
        facts["stop"].update(reason=private, workflow_id=private)
    cache.write_text(json.dumps(saved), encoding="utf-8")
    text = json.dumps(_needs(root))
    assert "someone" not in text and secret not in text


def test_a_staged_proposal_from_authoring_is_listed(root):
    source = "---\nid: role-maker\ntype: role\ntitle: Maker\nsource: internal\nowner: system\nconfidence: 0.9\n" \
             "effective_from: 2026-01-01\ntags: [making]\nrequired_ids: []\nallowed_tags: [making]\n" \
             "forbidden: []\n---\nMake things.\n"
    staged = authoring.stage_proposal(kind="role", target_id="role-maker", artifact_markdown=source,
                                      knowledge_dir=root / "knowledge", evals_dir=root / "evals" / "roles")
    item, = _needs(root)["items"]
    assert item["proposal_id"] == staged["proposal"]["id"] and item["since"]


def test_a_damaged_board_file_hides_no_waiting_item(root):
    _stop(root / "data", "stopped", workflow_run_id="a")
    folder = root / "data" / "project-board"
    folder.mkdir()
    (folder / "board.json").write_text("{", encoding="utf-8")
    reply = _needs(root)
    assert [(item["session_id"], item["feature"]) for item in reply["items"]] == [("stopped", None)]
    assert reply["unavailable"] == ["board"]


def test_a_data_folder_created_after_the_start_is_found_at_once(root):
    (root / "data").rmdir()
    board = project_board.Board(_org(root))
    assert board.reply({"kind": "needs"})["items"] == []
    _stop(root / "data", "stopped")
    assert [item["session_id"] for item in board.reply({"kind": "needs"})["items"]] == ["stopped"]


@pytest.mark.parametrize("damage", [{"watchdog": {"intervention": "text"}},
                                    {"role_id": 5, "watchdog": {"intervention": None}}])
def test_a_stop_that_cannot_be_made_out_is_reported_unless_closed(root, damage):
    _stop(root / "data", "damaged", **damage)
    for _ in range(2):  # The second reader starts from the cache.
        reply = project_board.Board(_org(root), write_cache=True).reply({"kind": "needs"})
        assert (reply["items"], reply["unavailable"]) == ([], ["stops"])
    _stop(root / "data", "damaged", completed=True, **damage)
    assert _needs(root)["unavailable"] == []


@pytest.mark.parametrize("field", ["run_id", "organization_id", "repository_id"])
def test_an_active_run_that_does_not_match_its_row_is_reported(managed, field):
    org, controller = managed

    def change(assignment, *values):
        with controller.store.transaction() as db:
            db.execute(f"UPDATE runs SET {assignment}", values)

    change("state=json_set(state,?,'another')", "$." + field)
    reply = _needs(org)
    assert (reply["items"], reply["unavailable"]) == ([], ["runs"])
    change("state=json_set(state,'$.status','cancelled')")
    assert _needs(org)["unavailable"] == []
    change("state=json_set(state,'$.status','ready'), organization_id='another'")
    assert _needs(org)["unavailable"] == []


def test_many_runs_share_one_controller_per_listing(managed, monkeypatch):
    org, controller = managed
    monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", "a1" * 32)
    controller.start("two", "Another task", "managed")
    built = []
    real = WorkflowAccess.controller
    monkeypatch.setattr(WorkflowAccess, "controller", lambda self: (built.append(1), real(self))[1])
    for expected in (1, 2):
        assert [row["health"] for row in manage_runs(org, {"action": "list"})["runs"]] == ["current", "current"]
        assert len(built) == expected


def test_a_first_read_over_budget_reports_progress_then_the_same_list(root, monkeypatch):
    _many_sessions(root / "data")
    _stop(root / "data", "stopped", workflow_run_id="a")
    _propose(root / "knowledge", "prop-a")
    whole = _needs(root)
    assert len(whole["items"]) == 2
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 0)
    _slow_reads(monkeypatch, lambda name: 0.02)
    boards, replies = {}, []
    while not replies or "reading" in replies[-1]:
        replies.append(project_board._request(root, boards, {"kind": "needs", "org": "default"}))
        assert len(replies) < 100
    *progress, listed = replies
    assert progress and all(set(reply) == {"reading"} for reply in progress)
    assert listed == whole


def test_a_session_still_to_be_read_again_makes_stops_unchecked(root, monkeypatch):
    path = _session(root / "data", "busy")
    board = project_board.Board(_org(root))
    assert board.reply({"kind": "needs"})["unavailable"] == []
    _stop(root / "data", "busy")
    real = project_board._read_snapshot

    def locked(target):
        if target == path:
            raise OSError("in use")
        return real(target)

    with monkeypatch.context() as busy:
        busy.setattr(project_board, "_read_snapshot", locked)
        reply = board.reply({"kind": "needs"})
        assert (reply["items"], reply["unavailable"]) == ([], ["stops"])
    reply = board.reply({"kind": "needs"})
    assert (len(reply["items"]), reply["unavailable"]) == (1, [])
