"""Built-in control results are reused only while they pass and nothing they test has changed."""

import json
import subprocess
import sys

import pytest

from pipeline import control_reuse, creative_memory_checks
from pipeline.control_reuse import ControlReuse, code_digest


def _row(passed=True):
    return {"task_id": "one", "agent_id": "control", "passed": passed, "score": float(passed), "faults": [],
            "timestamp": None}


def _reuse(folder, *fixtures, code="code"):
    return ControlReuse(folder, code).for_fixtures(fixtures)


@pytest.fixture
def code(monkeypatch):
    """Stand in for the hash of the sources."""
    current = ["code"]
    monkeypatch.setattr(control_reuse, "code_digest", lambda: current[0])
    return current


@pytest.fixture
def counted(code):
    calls = []

    def run(*rows):
        return lambda: calls.append(1) or list(rows or [_row()])

    return calls, run


def test_passing_results_are_reused_by_the_next_export(tmp_path, counted):
    calls, run = counted
    first = _reuse(tmp_path / "controls").rows("memory", run())
    assert _reuse(tmp_path / "controls").rows("memory", run()) == first == [_row()]
    assert len(calls) == 1


def test_controls_run_every_time_without_a_folder(counted):
    calls, run = counted
    for _ in range(2):
        ControlReuse().for_fixtures([]).rows("memory", run())
    assert len(calls) == 2


@pytest.mark.parametrize("rows", [[], [_row(), _row(False)]])
def test_a_failed_or_empty_result_is_never_kept(tmp_path, rows):
    calls = []
    for _ in range(2):
        assert _reuse(tmp_path).rows("memory", lambda: calls.append(1) or rows) == rows
    assert len(calls) == 2


def test_a_changed_fixture_or_day_runs_the_control_again(tmp_path, counted, monkeypatch):
    calls, run = counted
    fixture = tmp_path / "cases.json"
    fixture.write_text("[]", encoding="utf-8")
    _reuse(tmp_path / "controls", fixture).rows("feedback", run())
    fixture.write_text("[1]", encoding="utf-8")
    _reuse(tmp_path / "controls", fixture).rows("feedback", run())
    assert len(calls) == 2

    class Tomorrow(control_reuse.date):
        @classmethod
        def today(cls):
            return cls(2999, 1, 1)

    monkeypatch.setattr(control_reuse, "date", Tomorrow)
    _reuse(tmp_path / "controls", fixture).rows("feedback", run())
    assert len(calls) == 3


def test_changed_code_changes_the_digest(tmp_path, monkeypatch):
    source = tmp_path / "packages" / "pipeline" / "src" / "pipeline"
    other = tmp_path / "packages" / "harness" / "src" / "harness"
    source.mkdir(parents=True)
    other.mkdir(parents=True)
    (source / "control_reuse.py").write_text("", encoding="utf-8")
    (other / "a.py").write_text("one", encoding="utf-8")
    monkeypatch.setattr(control_reuse, "__file__", str(source / "control_reuse.py"))
    before = code_digest()
    # Python writes bytecode under a temporary name first, which can happen between two hashes.
    (other / "__pycache__").mkdir()
    (other / "__pycache__" / "a.cpython-312.pyc.140").write_bytes(b"partial")
    assert code_digest() == before
    (other / "a.py").write_text("two", encoding="utf-8")
    assert before and code_digest() != before
    monkeypatch.setattr(control_reuse, "__file__", str(tmp_path / "elsewhere" / "a" / "b" / "c" / "control_reuse.py"))
    assert code_digest() is None


@pytest.mark.parametrize("text", ["", "{", "[]", '{"key": "old", "rows": []}'])
def test_an_unusable_saved_result_is_replaced(tmp_path, counted, text):
    calls, run = counted
    (tmp_path / "memory.json").write_text(text, encoding="utf-8")
    _reuse(tmp_path).rows("memory", run())
    assert len(calls) == 1
    assert json.loads((tmp_path / "memory.json").read_text(encoding="utf-8"))["rows"] == [_row()]


def test_other_code_does_not_reuse_the_results(tmp_path, counted, code):
    calls, run = counted
    for code[0] in ("old", "new", None, None):
        _reuse(tmp_path, code=code[0]).rows("memory", run())
    assert len(calls) == 4


def test_a_result_is_not_kept_when_the_code_changed_meanwhile(tmp_path, counted, code):
    calls, run = counted
    reuse = _reuse(tmp_path)
    code[0] = "newer"
    reuse.rows("memory", run())
    code[0] = "code"
    _reuse(tmp_path).rows("memory", run())
    assert len(calls) == 2


def test_the_code_is_hashed_before_the_export_loads_it():
    # Otherwise an update during an export files the old code's pass under the new code's hash.
    probe = (
        "import os, sys; from pipeline import control_reuse as c; real = c.code_digest\n"
        "def digest():\n"
        # Bypass stdout buffering to check that the first line was already flushed.
        "    os.write(1, f'{os.getpid()}\\n'.encode())\n"
        "    print(sorted(m for m in sys.modules if m.startswith(('pipeline.', 'harness', 'knowledge'))))\n"
        "    return real()\n"
        "c.code_digest = digest; c.main(['unused', '--help'])"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True, timeout=60)
    pid, expected, modules = done.stdout.splitlines()[:3]
    assert pid == expected
    assert modules == "['pipeline.control_reuse']"


def test_the_default_export_gives_the_same_evaluations_from_kept_results(tmp_path, monkeypatch):
    def evaluations(name):
        assert control_reuse.main([str(tmp_path / "controls"), "--org", "default", "--skip-usage",
                                   "--out", str(tmp_path / name)]) == 0
        rows = json.loads((tmp_path / name / "evals.json").read_text(encoding="utf-8"))
        return [row for row in rows if row["agent_id"] in
                {"creative-memory", "workflow-recovery", "action-approvals", "shadowing", "portability", "trial",
                 "role-feedback-replay"}]

    first = evaluations("first")
    monkeypatch.setattr(creative_memory_checks, "controls", lambda: pytest.fail("This control ran again."))
    assert evaluations("second") == first
    assert {row["agent_id"] for row in first} >= {"creative-memory", "role-feedback-replay"}
