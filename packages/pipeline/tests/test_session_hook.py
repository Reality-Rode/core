import json
from pathlib import Path

from pipeline.session_hook import (
    admit_session,
    handoff_session,
    map_tool_action,
    record_session,
    show_session,
)
from pipeline.schema import EvalRow, TraceRow


def _find_knowledge_dir(start: Path) -> Path:
    for parent in [start] + list(start.parents):
        if (parent / "knowledge" / "policy-auth.md").exists():
            return parent / "knowledge"
    raise FileNotFoundError("knowledge/policy-auth.md not found in parents")


def test_new_session_admit_is_planner_and_writes_state(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    pack = admit_session("sess-1", "plan the auth rollout", knowledge_dir=kdir, data_dir=tmp_path)
    assert pack["ok"] is True
    assert pack["role_id"] == "role-planner"
    assert pack["step"] == 0
    assert pack["model_hint"] == "xai/grok-4.7#high"
    assert pack["injected_ids"][0] == "role-planner"
    # role-planner requires policy-auth, so the planner pack admits it.
    assert "policy-auth" in pack["injected_ids"]
    assert "edit-code" in pack["forbidden"]
    assert pack["required_ids"] == ["policy-auth"]
    assert "Not in Scope" in pack["pack_text"]
    assert (tmp_path / "role-sessions" / "sess-1.json").exists()

    # Same session admits again at the same step
    pack2 = admit_session("sess-1", "refine the acceptance checks", knowledge_dir=kdir, data_dir=tmp_path)
    assert pack2["role_id"] == "role-planner"
    assert pack2["step"] == 0

    shown = show_session("sess-1", data_dir=tmp_path)
    assert shown["ok"] is True
    assert shown["role_id"] == "role-planner"
    assert shown["step"] == 0


def test_handoff_advances_role_and_drops_previous_role_pack(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    admit_session("sess-2", "draft plan", knowledge_dir=kdir, data_dir=tmp_path)

    h = handoff_session("sess-2", "Plan ready: tasks A and B", knowledge_dir=kdir, data_dir=tmp_path)
    assert h["ok"] is True
    assert h["role_id"] == "role-coordinator"
    assert h["step"] == 1
    assert h["handoff"] == "Plan ready: tasks A and B"
    assert "role-planner" not in h["injected_ids"]

    next_pack = admit_session("sess-2", "split into non-overlapping tasks", knowledge_dir=kdir, data_dir=tmp_path)
    assert next_pack["role_id"] == "role-coordinator"
    assert next_pack["step"] == 1
    assert next_pack["handoff"] == "Plan ready: tasks A and B"
    assert "role-planner" not in next_pack["injected_ids"]
    assert "note-eval-on-dashboard" in next_pack["injected_ids"]
    assert "note-eval-on-dashboard" in next_pack["required_ids"]
    assert "Plan ready: tasks A and B" in next_pack["pack_text"]


def test_handoff_past_last_step_marks_workflow_complete(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    admit_session("sess-done", "start", knowledge_dir=kdir, data_dir=tmp_path)
    handoff_session("sess-done", "h1", knowledge_dir=kdir, data_dir=tmp_path)  # coordinator
    handoff_session("sess-done", "h2", knowledge_dir=kdir, data_dir=tmp_path)  # implementer
    tester = handoff_session("sess-done", "h3", knowledge_dir=kdir, data_dir=tmp_path)  # tester
    assert tester["role_id"] == "role-tester"
    reviewer = handoff_session("sess-done", "h4", knowledge_dir=kdir, data_dir=tmp_path)  # reviewer
    assert reviewer.get("completed") is not True
    assert reviewer["role_id"] == "role-reviewer"
    assert reviewer["step"] == 4
    sec = handoff_session("sess-done", "h5", knowledge_dir=kdir, data_dir=tmp_path)  # security reviewer
    assert sec.get("completed") is not True
    assert sec["role_id"] == "role-security-reviewer"
    assert sec["step"] == 5
    done = handoff_session("sess-done", "h6", knowledge_dir=kdir, data_dir=tmp_path)  # complete
    assert done["ok"] is True
    assert done["completed"] is True
    assert done["role_id"] is None
    assert done["step"] == 6


def test_record_pass_and_miss_and_shell_note(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    admit_session("sess-3", "x" * 100, knowledge_dir=kdir, data_dir=tmp_path)

    # Planner + edit-code => passed False
    miss = record_session("sess-3", ["edit-code src/app.py"], data_dir=tmp_path)
    assert miss["id"] == "run-sess-3-1"
    assert miss["agent_id"] == "role-planner"
    assert len(miss["task_id"]) == 80
    assert miss["passed"] is False
    assert miss["score"] == 0.0
    assert miss["faults"] == ["role-injection"]
    assert miss["spans"][0]["name"] == "role_pack"
    assert "role-planner" in miss["spans"][0]["injected_ids"]
    assert miss["spans"][1]["name"] == "scope_check"
    EvalRow.model_validate(miss)
    TraceRow.model_validate(miss)

    # Planner + "write a plan" => passed True
    ok = record_session("sess-3", ["write a plan"], data_dir=tmp_path)
    assert ok["id"] == "run-sess-3-2"
    assert ok["passed"] is True
    assert ok["score"] == 1.0
    assert ok["faults"] == []

    # Shell command note in reason
    with_shell = record_session("sess-3", [{"tool": "bash", "resource": "pytest"}], data_dir=tmp_path)
    assert with_shell["passed"] is True
    assert "shell" in with_shell["reason"].lower()

    lines = (tmp_path / "role-runs.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    parsed = json.loads(lines[0])
    assert parsed["id"] == "run-sess-3-1"


def test_map_tool_action():
    assert map_tool_action("write", "src/app.py") == ("edit-code src/app.py", False)
    assert map_tool_action("edit", "src/app.py") == ("edit-code src/app.py", False)
    assert map_tool_action("read", "README.md") == ("read README.md", False)
    assert map_tool_action("bash", "ls -la") == ("bash ls -la", True)


def test_suggest_role_picks_each_of_the_six_roles():
    from pipeline.session_hook import suggest_role

    kdir = _find_knowledge_dir(Path(__file__))
    cases = {
        "audit auth tokens for secrets and injection": "role-security-reviewer",
        "review this PR diff for bugs": "role-reviewer",
        "run pytest and verify acceptance checks": "role-tester",
        "fix the login bug in auth.py": "role-implementer",
        "design the caching architecture": "role-planner",
        "break the plan into non-overlapping tasks": "role-coordinator",
    }
    for task, expected in cases.items():
        out = suggest_role(task, kdir)
        assert out["suggested_role"] == expected, (task, out)
        assert 0.5 <= out["confidence"] <= 1.0, (task, out)
        assert out["matched_signals"], (task, out)
        assert len(out["candidates"]) <= 3
        assert out["candidates"][0]["role_id"] == expected


def test_suggest_role_research_prompt_picks_researcher():
    from pipeline.session_hook import suggest_role

    kdir = _find_knowledge_dir(Path(__file__))
    out = suggest_role("find ways to improve the app", kdir)
    assert out["suggested_role"] == "role-researcher", out
    assert out["confidence"] >= 0.5, out


def test_suggest_role_zero_signal_falls_back_with_low_confidence():
    from pipeline.session_hook import suggest_role

    kdir = _find_knowledge_dir(Path(__file__))
    out = suggest_role("hello there", kdir)
    assert out["suggested_role"] == "role-planner"
    assert out["confidence"] <= 0.2
    assert out["matched_signals"] == []


def test_suggest_role_discovers_new_custom_role(tmp_path: Path):
    import shutil

    from pipeline.session_hook import suggest_role

    kdir = _find_knowledge_dir(Path(__file__))
    custom = tmp_path / "knowledge"
    shutil.copytree(kdir, custom)
    (custom / "roles" / "role-docs-writer.md").write_text(
        """---
id: role-docs-writer
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-12-24
tags: [documentation]
required_ids: []
allowed_tags: [documentation]
forbidden: [edit-code]
output_contract: documentation pages that explain the change
---

The docs writer drafts documentation for the change.
""",
        encoding="utf-8",
    )
    out = suggest_role("write the documentation for the new endpoint", custom)
    assert out["suggested_role"] == "role-docs-writer", out
    assert out["confidence"] >= 0.5


def test_admit_includes_suggestion_without_changing_workflow_step(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    pack = admit_session(
        "sess-suggest",
        "audit auth tokens for secrets and injection",
        knowledge_dir=kdir,
        data_dir=tmp_path,
    )
    assert pack["role_id"] == "role-planner"
    assert pack["step"] == 0
    assert pack["suggested_role"] == "role-security-reviewer"
    assert pack["suggestion_confidence"] >= 0.5
    assert pack["suggestion_signals"]
    assert "role_suggestion_note" in pack
    assert "role-security-reviewer" in pack["role_suggestion_note"]
    assert "/role role-security-reviewer" in pack["role_suggestion_note"]

    h = handoff_session("sess-suggest", "plan ready", knowledge_dir=kdir, data_dir=tmp_path)
    assert h["role_id"] == "role-coordinator"
    assert h["step"] == 1
    again = admit_session("sess-suggest", "split into non-overlapping tasks", knowledge_dir=kdir, data_dir=tmp_path)
    assert again["role_id"] == "role-coordinator"
    assert again["step"] == 1
    assert again["suggested_role"] == "role-coordinator"
    assert "role_suggestion_note" not in again


def test_admit_auto_role_selects_suggested_role(tmp_path: Path):
    kdir = _find_knowledge_dir(Path(__file__))
    pack = admit_session(
        "sess-auto",
        "run pytest and verify acceptance checks",
        knowledge_dir=kdir,
        data_dir=tmp_path,
        auto_role=True,
    )
    assert pack["role_id"] == "role-tester"
    assert pack["suggested_role"] == "role-tester"
    assert pack["step"] == 3

    low = admit_session(
        "sess-auto-low",
        "hello there",
        knowledge_dir=kdir,
        data_dir=tmp_path,
        auto_role=True,
    )
    assert low["role_id"] == "role-planner"
    assert low["suggestion_confidence"] < 0.5


def test_switch_changes_role_and_rejects_unknown(tmp_path: Path):
    from pipeline.session_hook import switch_session

    kdir = _find_knowledge_dir(Path(__file__))
    admit_session("sess-switch", "draft plan", knowledge_dir=kdir, data_dir=tmp_path)
    switched = switch_session(
        "sess-switch",
        "role-reviewer",
        knowledge_dir=kdir,
        data_dir=tmp_path,
    )
    assert switched["ok"] is True
    assert switched["role_id"] == "role-reviewer"
    assert switched["step"] == 4
    assert switched["injected_ids"][0] == "role-reviewer"

    shown = show_session("sess-switch", data_dir=tmp_path)
    assert shown["role_id"] == "role-reviewer"

    bad = switch_session("sess-switch", "role-does-not-exist", knowledge_dir=kdir, data_dir=tmp_path)
    assert bad["ok"] is False
    assert "unknown role" in bad["error"]
    assert show_session("sess-switch", data_dir=tmp_path)["role_id"] == "role-reviewer"

    admit_session("sess-switch", "audit auth tokens for secrets and injection", knowledge_dir=kdir, data_dir=tmp_path)
    auto = switch_session("sess-switch", "auto", knowledge_dir=kdir, sessions_dir=tmp_path / "role-sessions")
    assert auto["ok"] is True
    assert auto["role_id"] == "role-security-reviewer"
