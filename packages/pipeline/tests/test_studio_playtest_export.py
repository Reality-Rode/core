"""Exercise the operator CLI and independent export without launching Unity."""

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest

from pipeline import export_ui, studio_playtest
from pipeline.org_context import resolve_org
from realityrode_runtime import studio_playtest as runtime


REVISION = "a" * 40
RUN_ID = "b" * 32
PRIVATE = "private-path-mark"
SIDECAR = Path("data/experiments/studio-playtest/latest.json")


def _valid_replay() -> dict:
    trials = []
    for fps in (30, 60):
        resume_ready = fps + fps // 2
        for lane in ("gap", "wall"):
            x = 0.0
            frames = []
            for index in range(2 * fps):
                first_dash = 0 <= index < fps // 5
                second_dash = resume_ready + 3 <= index < resume_ready + 3 + fps // 5
                if first_dash or second_dash:
                    x += 15 / fps
                    if lane == "wall":
                        x = min(x, 1.75)
                ready = index in (resume_ready, resume_ready + 1, resume_ready + 2)
                frames.append({
                    "frame": index,
                    "paused": fps // 2 <= index < fps,
                    "held": index not in (fps // 3, resume_ready + 2),
                    "started": index in (0, resume_ready + 3),
                    "x": x,
                    "ready": ready,
                    "cue": ready,
                })
            trials.append({"fps": fps, "lane": lane, "frames": frames})
    return {"schema": 1, "run_id": RUN_ID, "revision": REVISION, "trials": trials}


def _mock_runner(repo, revision, editor, output, *, timeout) -> dict:
    output.mkdir()
    report = _valid_replay()
    raw = json.dumps(report).encode()
    (output / "replay.json").write_bytes(raw)
    return {
        "schema": 1, "run_id": RUN_ID, "revision": revision, "editor_version": runtime.EDITOR_VERSION,
        "platform": "Win64", "build_sha256": "c" * 64, "report_sha256": hashlib.sha256(raw).hexdigest(),
        "report": report,
    }


def _args(output: Path, org: str = "default") -> list[str]:
    return [
        "--org", org, "--editor", f"{PRIVATE}/Unity.exe", "--revision", REVISION,
        "--output", str(output), "--timeout", "25", "--trust-project",
    ]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "engine"
    root.mkdir()
    (root / "knowledge").mkdir()
    monkeypatch.setattr(studio_playtest, "find_code_root", lambda: root)
    monkeypatch.setattr(runtime, "run_unity", _mock_runner)
    return root


def _named_org(root: Path, name: str, *, target: Path | None = None):
    org_root = root / "orgs" / name
    org_root.mkdir(parents=True)
    (org_root / "knowledge").mkdir()
    manifest = {"id": name, "name": name}
    if target is not None:
        manifest["target_repo"] = {"path": str(target)}
    (org_root / "org.yaml").write_text(json.dumps(manifest), encoding="utf-8")
    return resolve_org(root, name)


def _evals(path: Path) -> list[dict]:
    return json.loads((path / "evals.json").read_text(encoding="utf-8"))


def _playtest_only(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["agent_id"] == "studio-playtest"]


def test_export_rechecks_private_replay_and_keeps_it_out_of_production(checkout, tmp_path, monkeypatch):
    org = resolve_org(checkout)
    before = tmp_path / "before"
    export_ui.export_ui(before, org=org)
    assert _playtest_only(_evals(before)) == []

    output = tmp_path / PRIVATE
    assert studio_playtest.main(_args(output)) == 0
    snapshot = json.loads((checkout / SIDECAR).read_bytes())
    assert base64.b64decode(snapshot["replay_b64"]) == (output / "replay.json").read_bytes()

    def unexpected_launch(*args, **kwargs):
        pytest.fail("Export launched the project")

    monkeypatch.setattr(runtime, "run_unity", unexpected_launch)
    seen = []
    original = runtime.verify_replay

    def verify(report, run_id, revision):
        seen.append((report, run_id, revision))
        return original(report, run_id, revision)

    monkeypatch.setattr(runtime, "verify_replay", verify)
    after = tmp_path / "after"
    export_ui.export_ui(after, org=org)
    assert seen == [(_valid_replay(), RUN_ID, REVISION)]
    rows = _playtest_only(_evals(after))
    assert rows == [{
        "agent_id": "studio-playtest",
        "faults": [],
        "passed": True,
        "score": 1.0,
        "task_id": "Studio Dash supervised replay",
        "timestamp": None,
        "source": "playtest",
        "display_title": "Studio Dash supervised replay",
        "purpose": "Check the latest supervised replay against its expected behavior.",
        "expected_text": "The check should meet its stated criteria.",
        "observed_text": "The check passed.",
    }]
    for path in (after / "evals.json", after / "metrics.json", after / "production.jsonl"):
        text = path.read_text(encoding="utf-8")
        assert all(value not in text for value in (PRIVATE, RUN_ID, REVISION, "build_sha256", "trials"))
    assert "studio-playtest" not in (after / "agents.json").read_text(encoding="utf-8")
    assert json.loads((after / "metrics.json").read_bytes())["job_outcomes"] == json.loads(
        (before / "metrics.json").read_bytes()
    )["job_outcomes"]


def test_active_and_failed_attempts_replace_previous_pass(checkout, tmp_path, monkeypatch):
    assert studio_playtest.main(_args(tmp_path / "good")) == 0
    assert studio_playtest.eval_rows(checkout)[0]["passed"]

    def fail(*args, **kwargs):
        row = studio_playtest.eval_rows(checkout)[0]
        assert row["passed"] is False
        assert row["faults"] == ["Playtest attempt has no final result"]
        raise RuntimeError(f"Unity failure at {PRIVATE}")

    monkeypatch.setattr(runtime, "run_unity", fail)
    assert studio_playtest.main(_args(tmp_path / "bad")) == 1
    row = studio_playtest.eval_rows(checkout)[0]
    assert row["passed"] is False
    assert row["faults"] == ["Supervised playtest failed"]
    assert not (checkout / SIDECAR).with_suffix(".tmp").exists()
    assert PRIVATE not in json.dumps(row)


@pytest.mark.parametrize("corrupt", [
    b"{",
    b'{"org_id":"default","schema":0}',
    b'{"org_id":"default","schema":1,"schema":2}',
    b'{"schema":' + b'[' * 5000 + b'0' + b']' * 5000 + b',"org_id":"default"}',
    b'{"schema":' + b'1' * 5000 + b',"org_id":"default"}',
], ids=["truncated", "bad-schema", "duplicate-schema", "deep-schema", "long-integer"])
def test_new_run_replaces_malformed_local_snapshot(checkout, tmp_path, corrupt):
    path = checkout / SIDECAR
    path.parent.mkdir(parents=True)
    path.write_bytes(corrupt)
    assert studio_playtest.eval_rows(checkout)[0]["passed"] is False

    assert studio_playtest.main(_args(tmp_path / "out")) == 0
    assert studio_playtest.eval_rows(checkout)[0]["passed"] is True


@pytest.mark.parametrize("corrupt", [
    b'{"org_id":"other","org_id":"default","schema":1}',
    b'{"org_id":"default","org_id":"other","schema":1}',
    b'{"schema":' + b'[' * 5000 + b'0' + b']' * 5000 + br',"org_\u0069d":"other"}',
    b'{"schema":' + b'1' * 5000 + b',"org_id":"other"}',
    b'{"org_id":"other",',
], ids=["foreign-first", "foreign-last", "foreign-after-deep-schema", "foreign-after-long-integer", "truncated"])
def test_new_run_refuses_foreign_ownership_in_corrupt_snapshot(checkout, tmp_path, corrupt):
    path = checkout / SIDECAR
    path.parent.mkdir(parents=True)
    path.write_bytes(corrupt)
    output = tmp_path / "out"

    assert studio_playtest.eval_rows(checkout)[0]["passed"] is False
    assert studio_playtest.main(_args(output)) == 1
    assert not output.exists()
    assert path.read_bytes() == corrupt


def test_export_with_explicit_data_dir_omits_default_playtest(checkout, tmp_path):
    assert studio_playtest.main(_args(tmp_path / "out")) == 0
    override = tmp_path / "override"
    override.mkdir()
    destination = tmp_path / "export"
    assert export_ui.main([
        "--repo", str(checkout), "--org", "default", "--data-dir", str(override), "--out", str(destination),
    ]) == 0
    assert _playtest_only(_evals(destination)) == []


@pytest.mark.parametrize("field,value", [
    ("run_id", "d" * 32),
    ("revision", "d" * 40),
    ("report_sha256", "d" * 64),
    ("report_sha256", True),
    ("schema", True),
    ("editor_version", PRIVATE),
    ("replay_b64", "%%%invalid"),
])
def test_invalid_or_stale_snapshot_never_passes(checkout, tmp_path, field, value):
    assert studio_playtest.main(_args(tmp_path / "good")) == 0
    path = checkout / SIDECAR
    snapshot = json.loads(path.read_bytes())
    path.write_text(json.dumps({**snapshot, field: value}), encoding="utf-8")
    row = studio_playtest.eval_rows(checkout)[0]
    assert row["passed"] is False
    assert row["faults"] == ["Replay evidence is unavailable, stale, or invalid"]
    assert PRIVATE not in json.dumps(row)


def test_matching_digest_cannot_validate_bad_play(checkout, tmp_path):
    assert studio_playtest.main(_args(tmp_path / "good")) == 0
    path = checkout / SIDECAR
    snapshot = json.loads(path.read_bytes())
    report = _valid_replay()
    report["trials"][0]["frames"][0]["x"] = 0
    raw = json.dumps(report).encode()
    snapshot.update(replay_b64=base64.b64encode(raw).decode(), report_sha256=hashlib.sha256(raw).hexdigest())
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    assert studio_playtest.eval_rows(checkout)[0]["passed"] is False


def test_runner_return_must_match_actual_replay(checkout, tmp_path, monkeypatch):
    def stale(*args, **kwargs):
        result = _mock_runner(*args, **kwargs)
        result["run_id"] = "d" * 32
        return result

    monkeypatch.setattr(runtime, "run_unity", stale)
    assert studio_playtest.main(_args(tmp_path / "out")) == 1
    assert studio_playtest.eval_rows(checkout)[0]["faults"] == ["Supervised playtest failed"]


def test_org_evidence_cannot_be_read_or_overwritten_across_organizations(checkout, tmp_path, monkeypatch):
    target = tmp_path / "target"
    target.mkdir()
    studio = _named_org(checkout, "studio", target=target)
    other = _named_org(checkout, "other", target=target)
    runs = []

    def run(repo, revision, editor, output, *, timeout):
        runs.append((repo, revision, timeout))
        return _mock_runner(repo, revision, editor, output, timeout=timeout)

    monkeypatch.setattr(runtime, "run_unity", run)
    monkeypatch.setenv("RR_ORG", "other")
    assert studio_playtest.main(_args(tmp_path / "out", "studio")) == 0
    assert runs == [(target, REVISION, 25.0)]
    assert studio_playtest.eval_rows(checkout) == []
    assert studio_playtest.eval_rows(checkout, org=other) == []
    assert studio_playtest.eval_rows(checkout, org=studio)[0]["passed"]
    studio_export = tmp_path / "studio-export"
    export_ui.export_ui(studio_export, org=studio)
    assert _playtest_only(_evals(studio_export))[0]["passed"] is True

    stolen = other.org_root / SIDECAR
    stolen.parent.mkdir(parents=True)
    original = (studio.org_root / SIDECAR).read_bytes()
    stolen.write_bytes(original)
    exported = tmp_path / "other-export"
    export_ui.export_ui(exported, org=other)
    assert _playtest_only(_evals(exported))[0]["passed"] is False
    assert studio_playtest.main(_args(tmp_path / "second", "other")) == 1
    assert stolen.read_bytes() == original
    assert runs == [(target, REVISION, 25.0)]


def test_linked_snapshot_neither_reads_nor_overwrites_evidence(checkout, tmp_path):
    original = tmp_path / "foreign"
    original.write_text(f"private {PRIVATE}", encoding="utf-8")
    snapshot = checkout / SIDECAR
    snapshot.parent.mkdir(parents=True)
    os.link(original, snapshot)
    assert studio_playtest.eval_rows(checkout)[0]["passed"] is False
    assert studio_playtest.main(_args(tmp_path / "out")) == 1
    assert not (tmp_path / "out").exists()
    assert original.read_text(encoding="utf-8") == f"private {PRIVATE}"


def test_requires_trust_named_target_and_external_output(checkout, tmp_path):
    _named_org(checkout, "unconfigured")
    with pytest.raises(SystemExit) as missing_trust:
        studio_playtest.main(_args(tmp_path / "out")[:-1])
    assert missing_trust.value.code == 2
    assert studio_playtest.main(_args(tmp_path / "out", "unconfigured")) == 1
    assert studio_playtest.main(_args(checkout / "out")) == 1
    assert not (tmp_path / "out").exists()
    assert studio_playtest.eval_rows(checkout) == []
