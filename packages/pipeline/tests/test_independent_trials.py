import json
from pathlib import Path

import pytest

from pipeline import independent_trials as trials


def _file(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def _run(capsys, *args, expected=0):
    assert trials.main(list(args)) == expected
    raw = capsys.readouterr().out
    assert "private-alias" not in raw and "private-replay" not in raw
    return json.loads(raw)


def _project(domain="scene", owner="private-alias"):
    return dict(domain=domain, owner=owner, project="atrium" if domain == "scene" else "calendar",
                revision="a" * 40, verifier="private-replay", initial="closed", request="unlock",
                refused="skip", expected="open", transitions={"unlock": "open"})


def _prepare(tmp_path, capsys, project, independent=False):
    prefix = project["domain"]
    source = _file(tmp_path / f"{prefix}.json", project)
    flags = ["--confirm-independent"] if independent else []
    pin = _run(capsys, "prepare", "--project", source, "--confirm-permission", *flags)
    evidence = dict(trial_id=pin["trial_id"], revision=project["revision"], verifier=project["verifier"],
                    before="closed", observed="open", after_retry="open", applications=1, decision="accepted")
    return (source, _file(tmp_path / f"{prefix}.pin", pin), _file(tmp_path / f"{prefix}.obs", evidence))


def _update(path, **changes):
    p = Path(path)
    _file(p, {**json.loads(p.read_text(encoding="utf-8")), **changes})


def test_two_authorized_snapshots_reuse_real_workflow_and_report_decisions(tmp_path, capsys):
    scene = _prepare(tmp_path, capsys, _project(), True)
    other = _prepare(tmp_path, capsys, _project("non-code", "other"), True)
    args = ("compare", "--scene", *scene, "--non-code", *other)
    report = _run(capsys, *args)
    assert report["passed"] and len(report["trials"]) == 2
    assert all(len(row["controls"]) == 5 and all(row["controls"].values()) for row in report["trials"])
    _update(scene[2], decision="rejected")
    _update(other[2], after_retry="closed", applications=2)
    result = _run(capsys, *args, expected=1)
    first, second = result["trials"]
    assert not result["passed"] and not first["passed"] and not second["passed"]
    assert first["effect_matches"] and first["owner_decision"] == "rejected"
    assert not second["applied_once"] and not second["effect_matches"] and second["owner_decision"] == "accepted"


@pytest.fixture
def fast_controls(monkeypatch):
    def passed(*args):
        return dict(delivery=True, scope=True, recovery=True, evidence=True, revocation=True)

    monkeypatch.setattr(trials.portability_checks, "exercise_project", passed)


def test_rehearsal_does_not_qualify_and_same_owner_cannot_compare(tmp_path, capsys, fast_controls):
    scene = _prepare(tmp_path, capsys, _project())
    result = _run(capsys, "verify", "--trial", *scene)
    assert result["mode"] == "rehearsal" and result["passed"]
    other = _prepare(tmp_path, capsys, _project("non-code", "other"), True)
    _run(capsys, "compare", "--scene", *scene, "--non-code", *other, expected=1)
    scene = _prepare(tmp_path, capsys, _project(owner="other"), True)
    _run(capsys, "compare", "--scene", *scene, "--non-code", *other, expected=1)
    _run(capsys, "compare", "--non-code", *scene, "--scene", *other, expected=1)


@pytest.mark.parametrize("index,changes", [
    (0, {"initial": "different"}), (0, {"owner": "other"}), (1, {"mode": "independent"}),
    (2, {"revision": "b" * 40}), (2, {"verifier": "other"}), (2, {"trial_id": "stale"}),
    (2, {"before": "open"}), (2, {"applications": True}), (2, {"decision": "pending"}), (2, {"unknown": "private-alias"}),
])
def test_trial_refuses_changed_inputs_or_unaccepted_work(tmp_path, capsys, fast_controls, index, changes):
    paths = _prepare(tmp_path, capsys, _project())
    _update(paths[index], **changes)
    result = _run(capsys, "verify", "--trial", *paths, expected=1)
    assert not result["passed"]


def test_new_pin_invalidates_old_observation(tmp_path, capsys, fast_controls):
    paths = _prepare(tmp_path, capsys, _project())
    fresh = _run(capsys, "prepare", "--project", paths[0], "--confirm-permission")
    _file(tmp_path / "scene.pin", fresh)
    _run(capsys, "verify", "--trial", *paths, expected=1)


def test_prepare_refuses_missing_permission_and_unsafe_files(tmp_path, capsys):
    path = tmp_path / "private-alias.json"
    with pytest.raises(SystemExit):
        trials.main(["prepare", "--project", str(path)])
    capsys.readouterr()
    for text in ('{"owner":1,"owner":2}', "x" * 17000, "[" * 2000, "null"):
        path.write_text(text, encoding="utf-8")
        _run(capsys, "prepare", "--project", str(path), "--confirm-permission", expected=1)
    link = tmp_path / "alias"
    link.hardlink_to(path)
    _file(path, _project())
    _run(capsys, "prepare", "--project", str(link), "--confirm-permission", expected=1)


def test_incomplete_or_failed_controls_cannot_issue_pin(tmp_path, capsys, monkeypatch):
    source = _file(tmp_path / "project", _project())
    for checks in ({}, dict(delivery=True, evidence=True, scope=True, revocation=True, recovery=False)):
        monkeypatch.setattr(trials.portability_checks, "exercise_project", lambda *args: checks)
        assert "trial_id" not in _run(capsys, "prepare", "--project", source, "--confirm-permission", expected=1)


def test_dashboard_measures_actual_screening(monkeypatch):
    assert all(row["passed"] for row in trials.controls())
    monkeypatch.setattr(trials, "_binding", lambda *args: True)
    monkeypatch.setattr(trials, "_pair", lambda *args: True)
    assert [row["passed"] for row in trials.controls()] == [False, False]
