"""The live dashboard reads a Codex log again only when it is new or has grown."""

import json
import os

import pytest

from pipeline import export_ui, usage

TOTAL = {"input_tokens": 8, "cached_input_tokens": 4, "output_tokens": 4, "reasoning_output_tokens": 2}


def _event(kind, **payload):
    return json.dumps({"type": "event_msg", "timestamp": "2027-01-01T00:00:00Z", "payload": {"type": kind, **payload}}) + "\n"


def _turn(turn, scale=1, *, done=True):
    counts = {name: value * scale for name, value in TOTAL.items()}
    return (_event("task_started", turn_id=turn) + _event("token_count", info={"total_token_usage": counts})
            + (_event("task_complete", turn_id=turn) if done else ""))


class Logs:
    def __init__(self, root):
        self.root = root
        self.data = root / "data"
        self.paths = []
        self.scans = []
        self.saved = self.data / "experiments" / "usage" / "logs.json"
        (self.data / "role-sessions").mkdir(parents=True)

    def add(self, name, *turns, text=None):
        path = self.root / f"rollout-{name}.jsonl"
        meta = {"type": "session_meta", "payload": {"cwd": str(self.root), "id": name, "model_provider": "openai"}}
        path.write_text(json.dumps(meta) + "\n" + (text or "".join(map(_turn, turns))), encoding="utf-8")
        self.paths.append(path)
        return path

    def session(self, name, *turns):
        (self.data / "role-sessions" / f"{name}.json").write_text(
            json.dumps({"org_id": "studio", "task": name, "usage_turns": turns}), encoding="utf-8")

    def collect(self, keep=True):
        """Return the ledger and the logs that were read past their first line."""
        self.scans.clear()
        ledger = usage.collect(self.root, org_id="studio", data_dir=self.data, keep_receipts=keep)
        return ledger, [path.stem.removeprefix("rollout-") for path in self.scans]


@pytest.fixture
def logs(tmp_path, monkeypatch):
    found = Logs(tmp_path)
    monkeypatch.setattr(usage, "logs", lambda: iter(found.paths))
    monkeypatch.setattr(usage, "_log_scopes", lambda root: ([tmp_path], None))
    real = usage.turns

    def tracked(stream):
        found.scans.append(type(tmp_path)(stream.name))
        return real(stream)

    monkeypatch.setattr(usage, "turns", tracked)
    found.session("one", "a", "c")
    found.add("first", "a", "b")
    found.add("second", "c")
    return found


def test_unchanged_logs_are_read_once_with_the_same_ledger(logs):
    plain, _ = logs.collect(keep=False)
    assert not logs.saved.exists()
    first, scanned = logs.collect()
    assert scanned == ["first", "second"]
    again, scanned = logs.collect()
    assert scanned == []
    assert again == first == plain
    assert {row["id"]: row["usage"]["total"] for row in again["rows"]} == {"a": 12, "c": 12}


def test_a_grown_or_new_log_is_read_again(logs):
    live = logs.add("live", text=_turn("d", done=False))
    logs.session("two", "d")
    ledger, _ = logs.collect()
    assert next(row for row in ledger["rows"] if row["id"] == "d")["status"] == "live"
    with live.open("a", encoding="utf-8") as stream:
        stream.write(_event("task_complete", turn_id="d"))
    logs.add("new", "e")
    logs.session("three", "e")
    ledger, scanned = logs.collect()
    assert scanned == ["live", "new"]
    assert ledger == logs.collect(keep=False)[0]
    assert next(row for row in ledger["rows"] if row["id"] == "d")["status"] == "final"


def test_a_log_rewritten_at_the_same_size_is_read_again(logs):
    path = logs.paths[1]
    logs.collect()
    before = path.stat()
    path.write_text(path.read_text(encoding="utf-8").replace('"c"', '"z"'), encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000))
    assert path.stat().st_size == before.st_size
    assert logs.collect()[1] == ["second"]


def test_a_new_session_finds_its_turn_in_a_kept_log(logs):
    logs.collect()
    logs.session("later", "b")
    ledger, scanned = logs.collect()
    assert scanned == []
    assert next(row for row in ledger["rows"] if row["id"] == "b")["sessions"] == ["later"]


def test_stopping_early_keeps_the_logs_that_were_not_reached(logs):
    logs.collect()
    logs.session("one", "a")
    assert logs.collect()[1] == []
    assert len(json.loads(logs.saved.read_text(encoding="utf-8"))["logs"]) == 2


def test_a_deleted_log_is_forgotten(logs):
    logs.session("one", "a", "c", "never found")
    logs.collect()
    logs.paths.pop().unlink()
    logs.collect()
    [kept] = json.loads(logs.saved.read_text(encoding="utf-8"))["logs"].values()
    assert [turn["turn"] for turn in kept["turns"]] == ["a", "b"]


def _with_turn(**changes):
    return lambda saved: json.dumps({**saved, "logs": {
        log: {**kept, "turns": [{**turn, **changes} for turn in kept["turns"]]} for log, kept in saved["logs"].items()}})


@pytest.mark.parametrize("damage", [
    _with_turn(usage=5), _with_turn(usage={}), _with_turn(turn=[]), _with_turn(created=None), _with_turn(stage="x"),
    lambda saved: "[" * 200_000,
    lambda saved: "{", lambda saved: "[]", lambda saved: json.dumps({**saved, "version": "older"}),
    lambda saved: json.dumps({**saved, "logs": []}),
    lambda saved: json.dumps({**saved, "logs": {path: {**log, "turns": [{}]} for path, log in saved["logs"].items()}}),
])
def test_an_unusable_file_is_replaced(logs, damage):
    expected, _ = logs.collect()
    logs.saved.write_text(damage(json.loads(logs.saved.read_text(encoding="utf-8"))), encoding="utf-8")
    ledger, scanned = logs.collect()
    assert scanned == ["first", "second"] and ledger == expected
    assert logs.collect()[1] == []


def test_a_long_first_read_saves_its_progress(logs, monkeypatch):
    monkeypatch.setattr(usage._LogReceipts, "_SAVE_SECONDS", -1)
    monkeypatch.setattr(usage._LogReceipts, "save", lambda *_: pytest.fail("Cut off before the end."))
    with pytest.raises(pytest.fail.Exception):
        logs.collect()
    monkeypatch.undo()
    assert len(json.loads(logs.saved.read_text(encoding="utf-8"))["logs"]) == 2


def test_turns_before_a_malformed_record_still_count(logs):
    logs.add("broken", text=_turn("m") + _event("task_started"))
    logs.session("five", "m", "not there")
    plain, _ = logs.collect(keep=False)
    assert next(row for row in plain["rows"] if row["id"] == "m")["usage"]["total"] == 12
    assert logs.collect()[0] == plain
    assert logs.collect()[0] == plain


def test_only_counts_are_kept(logs):
    logs.add("private", text=_event("user_message", message="private words") + _turn("p"))
    logs.session("four", "p")
    logs.collect()
    text = logs.saved.read_text(encoding="utf-8")
    assert "private words" not in text
    allowed = {"turn", "created", "usage", "status", "calls", "model", "tier"}
    assert all(turn.keys() <= allowed for log in json.loads(text)["logs"].values() for turn in log["turns"])


def test_the_file_has_no_folder_names(logs):
    logs.collect()
    assert logs.root.name not in logs.saved.read_text(encoding="utf-8")


def test_a_refused_save_leaves_nothing_behind(logs, monkeypatch):
    expected, _ = logs.collect(keep=False)
    with monkeypatch.context() as refused:
        refused.setattr(type(logs.root), "replace", lambda *_: (_ for _ in ()).throw(PermissionError()))
        assert logs.collect()[0] == expected
    assert list(logs.saved.parent.iterdir()) == []


def test_copies_of_stopped_exports_are_removed(logs):
    logs.saved.parent.mkdir(parents=True)
    old, recent = (logs.saved.with_name(f"logs.json.{number}.tmp") for number in (1, 2))
    for path in (old, recent):
        path.write_text("{", encoding="utf-8")
    os.utime(old, (0, 0))
    logs.collect()
    assert not old.exists() and recent.exists()


def test_a_subagent_log_gives_the_same_ledger(logs):
    path = logs.add("child", text=_event("task_started", turn_id="copied") + _turn("s"))
    first, rest = path.read_text(encoding="utf-8").split("\n", 1)
    meta = json.loads(first)
    meta["payload"]["source"] = {"subagent": {}}
    path.write_text(json.dumps(meta) + "\n" + rest, encoding="utf-8")
    logs.session("six", "s", "copied")
    plain, _ = logs.collect(keep=False)
    assert logs.collect()[0] == logs.collect()[0] == plain


def test_keeping_receipts_needs_the_usage_export(tmp_path):
    with pytest.raises(SystemExit):
        export_ui.main(["--org", "default", "--out", str(tmp_path), "--keep-receipts"])
