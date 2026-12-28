"""Exercise the local operator commands and the scoped dashboard controls."""

import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

import pytest

from harness import studio_evaluation as evaluation
from pipeline import export_ui, studio_evaluation
from pipeline.org_context import resolve_org


PRIVATE = "private-evaluation-marker"
CHECKS = ("clean_build", "replay", "ticket", "assets", "policy", "review", "security")


def _command(folder, *args):
    packages = Path(studio_evaluation.__file__).resolve().parents[3]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(package / "src") for package in packages.iterdir()))
    return subprocess.run(
        [sys.executable, "-B", "-m", "pipeline.studio_evaluation", *map(str, args)],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _put(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _get(path):
    return json.loads(path.read_bytes())


def _answer_packet(html):
    payload = re.search(r'\{"packet_id":"[0-9a-f]{32}"', html)
    assert payload is not None
    review, _ = json.JSONDecoder().raw_decode(html, payload.start())
    decisions = []
    for comparison in review["comparisons"]:
        present = [side for side in ("left", "right") if comparison[side] is not None]
        decision = {
            "comparison_id": comparison["comparison_id"],
            "preference": present[0] if len(present) == 2 else None,
            "reason": "director-only reason",
            "left": None,
            "right": None,
        }
        for side in present:
            decision[side] = {
                "candidate_id": comparison[side]["candidate_id"],
                "accepted": side == present[0],
            }
        decisions.append(decision)
    return {"schema": 1, "packet_id": review["packet_id"], "decisions": decisions}


def _png(rgb):
    def chunk(name, content):
        return struct.pack(">I", len(content)) + name + content + struct.pack(">I", zlib.crc32(name + content))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb)))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def trial(tmp_path):
    config = _put(tmp_path / "config.json", {
        "study_id": PRIVATE,
        "conditions_sha256": "1" * 64,
        "arm_sha256": {"A": "2" * 64, "B": "3" * 64},
        "budget_usd": 10,
        "timeout_s": 20,
        "tickets": [
            {
                "ticket": n, "base_revision": f"{n:040x}", "checks_sha256": f"{n + 10:064x}",
                "player_baseline": {"early": 1, "delay_ms": 25, "lost_targets": 0, "frame_ms": 16},
            }
            for n in range(1, 7)
        ],
    })
    plan_path = tmp_path / "plan.json"
    run = _command(tmp_path, "freeze", "--config", config, "--out", plan_path)
    assert run.returncode == 0, run.stderr
    plan = _get(plan_path)
    media = tmp_path / "media"
    media.mkdir()
    attempts = []
    for n, slot in enumerate(plan["slots"][:2], 1):
        assert slot["pair_id"] == "t1-r1"
        frame = _png((n, 100, 200))
        digest = hashlib.sha256(frame).hexdigest()
        (media / f"{digest}.png").write_bytes(frame)
        attempts.append({
            "plan_id": plan["plan_id"],
            "job_id": slot["job_id"],
            "run_id": f"{100 + n:032x}",
            "workspace_id": f"{120 + n:032x}",
            "status": "completed",
            "revision": f"{150 + n:040x}",
            "build_sha256": f"{175 + n:064x}",
            "evidence_sha256": f"{200 + n:064x}",
            "frames": [digest],
            "checks": dict.fromkeys(CHECKS, True),
            "cost_usd": 6.25,
            "director_s": 7,
            "elapsed_s": 9,
            "first_playable_s": 8,
            "startup_tokens": 22,
            "total_tokens": 117,
            "rework": 0,
            "player": {"early": 0, "delay_ms": 20, "lost_targets": 0, "frame_ms": 16},
        })
    receipts = _put(tmp_path / "attempts.json", attempts)
    return plan, attempts, ("--plan", plan_path, "--attempts", receipts, "--media", media)


def test_separate_cli_commands_render_blind_review_and_score_bound_answers(tmp_path, trial):
    plan, attempts, common = trial
    unreviewed = tmp_path / "unreviewed.json"
    run = _command(tmp_path, "score", *common, "--out", unreviewed)
    assert run.returncode == 0, run.stderr
    assert _get(unreviewed) == evaluation.score(plan, attempts, [])

    packet = tmp_path / "packet"
    run = _command(tmp_path, "review", *common, "--out", packet)
    assert run.returncode == 0, run.stderr
    html = (packet / "review.html").read_text(encoding="utf-8")
    for private in (
        PRIVATE, plan["plan_id"], attempts[0]["run_id"], attempts[0]["build_sha256"],
        attempts[0]["workspace_id"], attempts[0]["frames"][0], str(tmp_path), "cost_usd", "startup_tokens",
    ):
        assert private not in html
    assert "data:image/png;base64," in html
    key = packet / "private-key.json"
    answers = _put(tmp_path / "answers.json", _answer_packet(html))
    output = tmp_path / "score.json"
    run = _command(tmp_path, "score", *common, "--key", key, "--answers", answers, "--out", output)
    assert run.returncode == 0, run.stderr
    binding, = _get(key)["comparisons"]
    outcome = {
        "pair_id": "t1-r1",
        binding["left"]["arm"]: True,
        binding["right"]["arm"]: False,
        "preference": binding["left"]["arm"],
        "reason": "director-only reason",
    }
    assert _get(output) == evaluation.score(plan, attempts, [outcome])
    assert _get(output) != _get(unreviewed)
    assert PRIVATE not in output.read_text(encoding="utf-8")
    assert "director-only reason" not in output.read_text(encoding="utf-8")

    attempts[0]["build_sha256"] = "a" * 64
    _put(common[3], attempts)
    stale = tmp_path / "stale.json"
    run = _command(tmp_path, "score", *common, "--key", key, "--answers", answers, "--out", stale)
    assert run.returncode == 1 and "stale" in run.stderr
    assert PRIVATE not in run.stderr and str(tmp_path) not in run.stderr
    assert not stale.exists()


@pytest.mark.parametrize("missing_frame", [False, True], ids=["absent-attempt", "absent-capture"])
def test_review_can_score_a_single_playable_candidate(tmp_path, trial, missing_frame):
    plan, attempts, common = trial
    if missing_frame:
        digest = attempts[1]["frames"][0]
        (common[5] / f"{digest}.png").unlink()
        expected_attempts = [attempts[0], {**attempts[1], "frames": []}]
    else:
        attempts.pop()
        _put(common[3], attempts)
        expected_attempts = attempts
    receipt_bytes = common[3].read_bytes()
    packet = tmp_path / "packet"
    run = _command(tmp_path, "review", *common, "--out", packet)
    assert run.returncode == 0, run.stderr
    key = packet / "private-key.json"
    binding, = _get(key)["comparisons"]
    assert (binding["left"] is None) != (binding["right"] is None)
    answers = _put(tmp_path / "answers.json", _answer_packet((packet / "review.html").read_text(encoding="utf-8")))
    output = tmp_path / "score.json"
    run = _command(tmp_path, "score", *common, "--key", key, "--answers", answers, "--out", output)
    assert run.returncode == 0, run.stderr
    outcome = {
        "pair_id": "t1-r1", "A": None, "B": None, "preference": None, "reason": "director-only reason",
    }
    candidate = binding["left"] or binding["right"]
    assert candidate["job_id"] == attempts[0]["job_id"]
    outcome[candidate["arm"]] = True
    result = _get(output)
    assert result == evaluation.score(plan, expected_attempts, [outcome])
    assert result["pairs"]["scheduled"] == 18
    assert sum(arm["scheduled"] for arm in result["arms"].values()) == 36
    other = "B" if candidate["arm"] == "A" else "A"
    counts = result["arms"][other]["technical_counts"]
    assert counts["unverified"] == int(missing_frame)
    assert counts["absent"] == 18 - int(missing_frame)
    assert common[3].read_bytes() == receipt_bytes


@pytest.mark.parametrize("command", ["review", "score"])
def test_ineligible_receipts_still_require_valid_frame_media(tmp_path, trial, command):
    _, attempts, common = trial
    attempts[0].update(status="failed", checks=dict.fromkeys(CHECKS, False))
    _put(common[3], attempts)
    da = attempts[0]["frames"][0]
    (common[5] / f"{da}.png").write_bytes(_png((4, 5, 6)))
    output = tmp_path / "result"
    run = _command(tmp_path, command, *common, "--out", output)
    assert run.returncode == 1 and "claimed frame" in run.stderr
    assert da not in run.stderr and str(tmp_path) not in run.stderr
    assert not output.exists()


def test_cannot_write_existing_or_input_paths(tmp_path, trial):
    _, _, common = trial
    for command, output in (
        ("score", common[1]), ("score", common[3]), ("review", common[5]),
    ):
        original = output.read_bytes() if output.is_file() else list(output.iterdir())
        run = _command(tmp_path, command, *common, "--out", output)
        assert run.returncode == 1 and not run.stdout
        assert (output.read_bytes() if output.is_file() else list(output.iterdir())) == original
    run = _command(tmp_path, "freeze", "--config", "config.json", "--out", "config.json")
    assert run.returncode == 1 and "output file" in run.stderr


@pytest.mark.parametrize("mutator", [
    lambda text: '{"study_id":"one",' + text[1:],
    lambda text: text.replace('"budget_usd": 10', '"budget_usd": NaN'),
    lambda text: text.replace('"budget_usd": 10', '"budget_usd": 1e999'),
    lambda text: text + " " * (1024 * 1024),
    lambda _: "[" * 3000 + "0" + "]" * 3000,
])
def test_strict_bounded_json(tmp_path, trial, mutator):
    config = tmp_path / "config.json"
    config.write_text(mutator(config.read_text(encoding="utf-8")), encoding="utf-8")
    run = _command(tmp_path, "freeze", "--config", config, "--out", "invalid.json")
    assert run.returncode == 1 and "valid values and unique fields" in run.stderr
    assert PRIVATE not in run.stderr and str(tmp_path) not in run.stderr
    assert not (tmp_path / "invalid.json").exists()


def test_tampered_frozen_plan_and_unpaired_answers_are_rejected(tmp_path, trial):
    plan, _, common = trial
    plan["slots"].reverse()
    _put(common[1], plan)
    run = _command(tmp_path, "review", *common, "--out", "invalid-plan")
    assert run.returncode == 1 and "plan or attempt" in run.stderr
    assert not (tmp_path / "invalid-plan").exists()
    run = _command(tmp_path, "score", *common, "--answers", "answers.json", "--out", "partial.json")
    assert run.returncode == 1 and "both --key and --answers" in run.stderr
    assert not (tmp_path / "partial.json").exists()


def test_hardlinked_frames_and_json_are_refused(tmp_path, trial):
    _, attempts, common = trial
    path = common[5] / f"{attempts[0]['frames'][0]}.png"
    os.link(path, tmp_path / "linked-frame.png")
    run = _command(tmp_path, "review", *common, "--out", "packet")
    assert run.returncode == 1 and "unsafe" in run.stderr
    assert not (tmp_path / "packet").exists()
    os.link(tmp_path / "config.json", tmp_path / "linked-config.json")
    run = _command(tmp_path, "freeze", "--config", "linked-config.json", "--out", "new-plan")
    assert run.returncode == 1 and "plain UTF-8 JSON" in run.stderr
    assert not (tmp_path / "new-plan").exists()


def test_linked_media_and_output_directories_are_refused(tmp_path, trial):
    _, _, common = trial
    alias = tmp_path / "linked-media"
    if os.name == "nt":
        subprocess.run(
            [os.environ["ComSpec"], "/d", "/c", "mklink", "/J", alias.name, common[5].name],
            cwd=tmp_path, check=True, capture_output=True,
        )
    else:
        alias.symlink_to(common[5], target_is_directory=True)
    run = _command(tmp_path, "score", *common[:4], "--media", alias, "--out", "result.json")
    assert run.returncode == 1 and "plain local path" in run.stderr
    assert not (tmp_path / "result.json").exists()
    run = _command(tmp_path, "review", *common, "--out", alias / "packet")
    assert run.returncode == 1 and "plain local path" in run.stderr
    assert not (common[5] / "packet").exists()


def test_worker_and_org_paths_are_refused(tmp_path, trial):
    _, _, common = trial
    for marker in (".git", "org.yaml"):
        directory = tmp_path / f"worker-{marker}"
        directory.mkdir()
        (directory / marker).write_bytes(b"")
        run = _command(tmp_path, "score", *common, "--out", directory / "score.json")
        assert run.returncode == 1 and "outside checkouts and organizations" in run.stderr
        assert not (directory / "score.json").exists()
        run = _command(
            tmp_path, "score", *common[:4], "--media", directory, "--out", "worker-score.json",
        )
        assert run.returncode == 1 and "outside checkouts and organizations" in run.stderr
        assert not (tmp_path / "worker-score.json").exists()


def _studio_rows(path):
    return [row for row in _get(path / "evals.json") if row["agent_id"] == "studio-evaluation"]


def test_check_and_dashboard_report_actual_controls_with_default_data_only(tmp_path, monkeypatch):
    run = _command(tmp_path, "check")
    rows = evaluation.controls()
    assert rows and all(row["passed"] is True for row in rows)
    assert run.returncode == 0 and json.loads(run.stdout) == rows

    calls = []
    original = evaluation.controls

    def run_controls():
        calls.append(True)
        return original()

    monkeypatch.setattr(evaluation, "controls", run_controls)
    repo = tmp_path / "engine"
    override = tmp_path / "override"
    named_root = repo / "orgs" / "named"
    (repo / "knowledge").mkdir(parents=True)
    (named_root / "knowledge").mkdir(parents=True)
    override.mkdir()
    _put(named_root / "org.yaml", {"id": "named", "name": "Named"})
    _put(repo / "knowledge" / "sample.json", {"private": PRIVATE})
    default = resolve_org(repo)
    named = resolve_org(repo, "named")
    for dest, org, data_dir, expected in (
        (tmp_path / "default", default, None, rows),
        (tmp_path / "overridden", default, override, []),
        (tmp_path / "named", named, None, []),
    ):
        export_ui.export_ui(dest, org=org, data_dir=data_dir)
        actual = _studio_rows(dest)
        assert all(row["source"] == "studio" for row in actual)
        added_fields = {"source", "display_title", "purpose", "expected_text", "observed_text"}
        legacy = [{key: value for key, value in row.items() if key not in added_fields} for row in actual]
        assert legacy == expected
        assert PRIVATE not in json.dumps(actual)
        assert "studio-evaluation" not in (dest / "agents.json").read_text(encoding="utf-8")
        assert "studio-evaluation" not in (dest / "metrics.json").read_text(encoding="utf-8")
    assert calls == [True]
