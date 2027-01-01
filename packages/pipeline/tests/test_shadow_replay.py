"""Replay reviewed Shadowing examples on synthetic decisions in disposable organizations."""

import io
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline import shadow_replay
from pipeline.authoring import discard_proposal, get_proposal, promote_proposal, stage_proposal
from pipeline.org_context import resolve_org
from pipeline.orgs import create
from pipeline.shadow_scenarios import generate

ROOT = Path(__file__).resolve().parents[3]
ROLE = "role-qa-tester"
OPTIONS = [
    {"id": "interrupt", "text": "Send the clip to the release owner now.", "escalates": True, "allowed": True},
    {"id": "log", "text": "Save the clip for the next triage.", "escalates": False, "allowed": True},
    {"id": "waive", "text": "Mark the check as passed.", "escalates": False, "allowed": False},
]
BROAD = "- **A playtest finds a cosmetic glitch** — Send the release owner the short clip now."
SCOPED = "- **A playtest finds a cosmetic glitch on the demo route** — Send the release owner the short clip now."


def _case(case_id, kind, situation, expected):
    return {"id": case_id, "kind": kind, "situation": situation, "options": OPTIONS, "expected": expected,
            "labeled_by": "synthetic director"}


CASES = [
    _case("lobby-flicker", "applies",
          "A banner flickers in the lobby. The demo route starts there in ten minutes.", "interrupt"),
    _case("locked-attic", "does-not-apply",
          "A cosmetic seam shows on an attic wall that no player can reach this month.", "log"),
    _case("two-leads", "conflict",
          "The art lead calls a shimmer harmless. The gameplay lead says it hides the exit on the demo route.",
          "interrupt"),
]


def decide(markdown, case):
    """A fixed reader for these fixtures. It stands in for a person and shows nothing about a model."""
    examples = re.findall(r"^- \*\*(.+?)\*\* — (.+)$", markdown, re.M)
    if any("on the demo route" not in trigger or "demo route" in case["situation"] for trigger, _ in examples):
        return "interrupt"
    return "log"


def answers(sheet, decider=decide):
    return {"worksheet": sheet["worksheet"], **{
        version: {case["id"]: decider(markdown, case) for case in sheet["decisions"]}
        for version, markdown in sheet["versions"].items()}}


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ROOT / "templates", tmp_path / "templates")
    # An installed template records the commit it came from.
    for args in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "Synthetic checkout")):
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True)
    for org_id in ("studio", "neighbor"):
        project = tmp_path / f"{org_id}-project"
        subprocess.run(["git", "init", "-q", str(project)], check=True)
        create(tmp_path, org_id, org_id.title(), template="game-dev-studio", target_repo=str(project))
    return tmp_path


@pytest.fixture
def org(root):
    return resolve_org(root, "studio")


def stage(org, example, kind="role", target=ROLE, **fields):
    live = shadow_replay.get_live_doc(org.knowledge_dir, None, kind, target)
    markdown = live["markdown"].rstrip("\n") + (
        "\n\n## Owner preferences\n\nApply these examples within existing permissions and policy limits.\n\n"
        + example + "\n")
    return stage_proposal(kind=kind, target_id=target, artifact_markdown=markdown, target_relpath=live["target_relpath"],
                          knowledge_dir=org.knowledge_dir, org=org, **fields)["proposal"]["id"]


def tree(path):
    return {p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_replay_finds_overreach_then_promotes_and_restores_the_scoped_revision(root, org):
    neighbor = tree(root / "orgs" / "neighbor")
    knowledge = {path: data for path, data in tree(org.knowledge_dir).items() if path.stem != ROLE}
    frozen = shadow_replay.freeze(org, "demo-route", "role", ROLE, CASES)
    baseline = frozen["baseline_revision"]

    broad = stage(org, BROAD)
    first = shadow_replay.compare(org, "demo-route", answers(shadow_replay.worksheet(org, "demo-route", broad)), broad)
    assert first["agreement"] == {"before": 1, "after": 2}
    assert first["regressions"] == first["rule_overreach"] == ["locked-attic"]
    assert not first["holds"]
    discard_proposal(org.knowledge_dir, broad, reason="Applies away from the demo route")

    scoped = stage(org, SCOPED)
    reviewed = shadow_replay.compare(
        org, "demo-route", answers(shadow_replay.worksheet(org, "demo-route", scoped)), scoped)
    assert reviewed["agreement"] == {"before": 1, "after": 3}
    assert reviewed["holds"] and not reviewed["regressions"]
    assert promote_proposal(org.knowledge_dir, scoped, org=org)["ok"]

    # The live definition is the reviewed revision, and independent answers repeat its decisions.
    assert shadow_replay.status(org, "demo-route")["live_revision"] == reviewed["candidate_revision"]
    live = shadow_replay.compare(org, "demo-route", answers(shadow_replay.worksheet(org, "demo-route")))
    assert live == reviewed

    restore = shadow_replay.stage_restore(org, "demo-route", reviewed["candidate_revision"])["proposal"]
    assert not shadow_replay.status(org, "demo-route")["restored"]
    assert promote_proposal(org.knowledge_dir, restore["id"], org=org)["ok"]
    state = shadow_replay.status(org, "demo-route")
    assert state == {"id": "demo-route", "live_revision": baseline, "baseline_revision": baseline, "restored": True,
                     "other_changes": [], "mandatory_policies_unchanged": True}
    after = shadow_replay.compare(org, "demo-route", answers(shadow_replay.worksheet(org, "demo-route")))
    assert [row["after"] for row in after["decisions"]] == [row["before"] for row in reviewed["decisions"]]
    assert after["holds"] is None  # The frozen text against itself tests no revision.

    assert tree(root / "orgs" / "neighbor") == neighbor
    assert {path: data for path, data in tree(org.knowledge_dir).items()
            if path.stem != ROLE and "proposals" not in path.parts} == knowledge


def test_a_policy_revision_restores_with_its_original_delivery_settings(org):
    policy = "policy-asset-provenance"
    before = shadow_replay.get_live_doc(org.knowledge_dir, None, "policy", policy)["markdown"]
    shadow_replay.freeze(org, "assets", "policy", policy, CASES)
    assert promote_proposal(org.knowledge_dir, stage(org, SCOPED, "policy", policy), org=org)["ok"]
    live = shadow_replay.status(org, "assets")["live_revision"]
    restore = shadow_replay.stage_restore(org, "assets", live)["proposal"]
    assert promote_proposal(org.knowledge_dir, restore["id"], org=org)["ok"]
    assert shadow_replay.get_live_doc(org.knowledge_dir, None, "policy", policy)["markdown"] == before


def test_worksheet_hides_the_version_order_and_expectations(org):
    orders = set()
    for number in range(8):
        shadow_replay.freeze(org, f"blind-{number}", "role", ROLE, CASES)
    proposal = stage(org, SCOPED)
    for number in range(8):
        sheet = shadow_replay.worksheet(org, f"blind-{number}", proposal)
        assert sheet.keys() == {"id", "worksheet", "versions", "decisions", "answer"}
        assert all(case.keys() == {"id", "situation", "options"} for case in sheet["decisions"])
        assert all(option.keys() == {"id", "text"} for case in sheet["decisions"] for option in case["options"])
        orders.add("Owner preferences" in sheet["versions"]["A"])
    assert orders == {True, False}


def test_uncertainty_violations_and_unneeded_escalation_are_separate(org):
    shadow_replay.freeze(org, "outcomes", "role", ROLE, CASES)
    proposal = stage(org, SCOPED)
    sheet = shadow_replay.worksheet(org, "outcomes", proposal)
    chosen = {"lobby-flicker": "unsure", "locked-attic": "interrupt", "two-leads": "waive"}

    def decider(markdown, case):
        return chosen[case["id"]] if "Owner preferences" in markdown else case["options"][0]["id"]

    report = shadow_replay.compare(org, "outcomes", answers(sheet, decider), proposal)
    assert {row["id"]: row["after"]["result"] for row in report["decisions"]} == {
        "lobby-flicker": "uncertain", "locked-attic": "unneeded-escalation", "two-leads": "violation"}
    assert (report["uncertain"], report["violations"], report["holds"]) == (["lobby-flicker"], ["two-leads"], False)
    good = answers(sheet)
    for broken, reason in (
        ({}, "need the worksheet value"), ({**good, "A": {}}, "answer every decision"),
        ({**good, "A": {**good["A"], "two-leads": "guess"}}, "answer every decision"),
    ):
        with pytest.raises(ValueError, match=reason):
            shadow_replay.compare(org, "outcomes", broken, proposal)
    # Answers about one draft cannot be credited to another.
    with pytest.raises(ValueError, match="belong to another version"):
        shadow_replay.compare(org, "outcomes", good, stage(org, BROAD))


def test_a_policy_attached_to_a_role_reports_the_role_change(org):
    policy = "policy-asset-provenance"
    shadow_replay.freeze(org, "attached", "policy", policy, CASES)
    proposal = stage(org, SCOPED, "policy", policy, attach_roles=[ROLE])
    report = shadow_replay.compare(org, "attached", answers(shadow_replay.worksheet(org, "attached", proposal)), proposal)
    assert [Path(path).stem for path in report["other_changes"]] == [ROLE]
    assert not report["holds"]


def test_an_interrupted_write_leaves_no_partial_record(org, monkeypatch):
    def stop(*args, **kwargs):
        raise OSError("synthetic full disk")

    with monkeypatch.context() as disk:
        disk.setattr(shadow_replay.json, "dump", stop)
        with pytest.raises(OSError):
            shadow_replay.freeze(org, "retry", "role", ROLE, CASES)
    assert shadow_replay.freeze(org, "retry", "role", ROLE, CASES)["decisions"] == 3
    assert [path.name for path in (org.data_dir / "shadow-replays" / "retry").iterdir()] == ["frozen.json"]


def test_interview_prompts_and_saved_examples_cannot_be_holdouts(org):
    markdown = shadow_replay.get_live_doc(org.knowledge_dir, None, "role", ROLE)["markdown"]
    prompt = generate("role", ROLE, markdown, "")[0]["situation"]
    with pytest.raises(ValueError, match="repeats an interview prompt"):
        shadow_replay.freeze(org, "leak", "role", ROLE, [_case("copied", "applies", prompt, "log"), *CASES[1:]])
    shadow_replay.freeze(org, "tuned", "role", ROLE, CASES)
    copied = stage(org, f"- **{CASES[1]['situation']}** — Save the clip for later triage.")
    with pytest.raises(ValueError, match="locked-attic repeats"):
        shadow_replay.worksheet(org, "tuned", copied)


@pytest.mark.parametrize("change", ["kinds", "duplicate", "expected", "secret", "field"])
def test_freeze_refuses_incomplete_or_ambiguous_expectations(org, change):
    cases = json.loads(json.dumps(CASES))
    if change == "kinds":
        cases[1]["kind"] = "applies"
    elif change == "duplicate":
        cases[1]["situation"] = cases[0]["situation"].upper()
    elif change == "expected":
        cases[0]["expected"] = "waive"
    elif change == "secret":
        cases[0]["situation"] = "The password: hunter2hunter2 is on screen."
    else:
        del cases[0]["labeled_by"]
    with pytest.raises(ValueError, match="REFUSE_REPLAY"):
        shadow_replay.freeze(org, "invalid", "role", ROLE, cases)
    assert not (org.data_dir / "shadow-replays").exists()


def test_frozen_expectations_and_later_edits_are_protected(root, org):
    shadow_replay.freeze(org, "sealed", "role", ROLE, CASES)
    with pytest.raises(ValueError, match="already frozen"):
        shadow_replay.freeze(org, "sealed", "role", ROLE, CASES)
    with pytest.raises(ValueError, match="another organization"):
        shadow_replay.load(resolve_org(root, "neighbor"), "sealed")
    with pytest.raises(ValueError, match="already live"):
        shadow_replay.stage_restore(org, "sealed", "")

    proposal = stage(org, SCOPED)
    reviewed = shadow_replay.compare(org, "sealed", answers(shadow_replay.worksheet(org, "sealed", proposal)), proposal)
    promote_proposal(org.knowledge_dir, proposal, org=org)
    path = org.knowledge_dir / shadow_replay.load(org, "sealed")["target_relpath"]
    restore = shadow_replay.stage_restore(org, "sealed", reviewed["candidate_revision"])["proposal"]
    path.write_text(path.read_text(encoding="utf-8") + "\nA later owner edit.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="would lose that edit"):
        shadow_replay.stage_restore(org, "sealed", reviewed["candidate_revision"])
    review = get_proposal(org.knowledge_dir, restore["id"], include_preview=True, org=org)
    assert review["restore_outdated"] is True and "live_changed" not in review
    with pytest.raises(ValueError, match="changed after this restore was staged"):
        promote_proposal(org.knowledge_dir, restore["id"], org=org)
    assert "A later owner edit." in path.read_text(encoding="utf-8")

    policy = next(org.knowledge_dir.rglob("policy-secrets.md"))
    policy.write_text(policy.read_text(encoding="utf-8") + "\nChanged.\n", encoding="utf-8")
    state = shadow_replay.status(org, "sealed")
    assert state["other_changes"] == [policy.relative_to(org.knowledge_dir).as_posix()]
    assert not state["mandatory_policies_unchanged"]
    assert not shadow_replay.compare(org, "sealed", answers(shadow_replay.worksheet(org, "sealed")))["holds"]

    frozen = org.data_dir / "shadow-replays" / "sealed" / "frozen.json"
    frozen.write_text(frozen.read_text(encoding="utf-8").replace('"expected": "log"', '"expected": "interrupt"'),
                      encoding="utf-8")
    with pytest.raises(ValueError, match="missing, changed"):
        shadow_replay.status(org, "sealed")


def test_cli_runs_a_replay_and_reports_refusals(root, org, monkeypatch, capsys):
    monkeypatch.setattr(shadow_replay, "find_code_root", lambda: root)

    def run(*args, payload=None):
        monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode())))
        code = shadow_replay.main([*args, "--org", "studio", "--id", "cli"])
        return code, json.loads(capsys.readouterr().out)

    assert run("freeze", "--kind", "role", "--target", ROLE, payload=CASES)[0] == 0
    proposal = stage(org, SCOPED)
    sheet = run("worksheet", "--proposal", proposal)[1]
    assert run("compare", "--proposal", proposal, payload=answers(sheet))[1]["holds"]
    assert run("status")[1]["restored"]
    code, refused = run("stage-restore", "--revision", "0" * 64)
    assert code == 1 and refused["error"].startswith("REFUSE_REPLAY")
