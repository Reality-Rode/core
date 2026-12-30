"""Agent files for Claude Code: content, freshness, previews and the role an agent gets."""
from pathlib import Path

import pytest
import yaml

from pipeline import claude_agents
from test_claude_hook import CHILD, SESSION, host  # noqa: F401 - a fixture

ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE = ROOT / "knowledge"
ROLE = """---
id: role-checker
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
model_hint: openai/some-model#high
model_hints:
  anthropic: anthropic/claude-opus-5-6#high
forbidden: [edit-code]
output_contract: "a list: one line for each finding"
---

# Checker

The checker "reads" the change: nothing else. It never edits.
"""


@pytest.fixture
def role(tmp_path):
    path = tmp_path / "knowledge" / "roles" / "role-checker.md"
    path.parent.mkdir(parents=True)
    path.write_text(ROLE, encoding="utf-8")
    return path


def fields(content):
    return yaml.safe_load(content.split("---", 2)[1])


def test_the_plugin_has_the_current_agent_for_every_role():
    folder = ROOT / "integrations" / "claude-code" / "agents"
    states = claude_agents.compare(folder, claude_agents.generate(KNOWLEDGE))
    assert set(states.values()) == {"current"}, "Run: python -m pipeline.claude_agents --plugin --write"
    assert len(states) == len(list(folder.iterdir())) == 8


def test_a_role_becomes_an_agent(role):
    content = claude_agents.render(role)
    assert fields(content) == {
        "name": "rr-checker", "model": "claude-opus-5-6", "effort": "high", "disallowedTools": "Edit, Write, MultiEdit, NotebookEdit",
        "description": 'RealityRode role role-checker. The checker "reads" the change: nothing else.'}
    assert "Reply with: a list: one line for each finding" in content
    # The hook sends the instructions, so that a policy change needs no new file.
    assert "It never edits" not in content


@pytest.mark.parametrize("hint", ["", "  openai: openai/some-model#high", "  anthropic: ''"])
def test_no_claude_hint_means_no_model(role, hint):
    role.write_text(ROLE.replace("  anthropic: anthropic/claude-opus-5-6#high", hint), encoding="utf-8")
    assert not {"model", "effort"} & fields(claude_agents.render(role)).keys()


def test_an_unknown_effort_is_left_out(role):
    role.write_text(ROLE.replace("5-6#high", "5-6#extreme"), encoding="utf-8")
    assert fields(claude_agents.render(role))["model"] == "claude-opus-5-6" and "effort" not in fields(claude_agents.render(role))


def test_a_role_that_may_edit_keeps_its_tools(role):
    role.write_text(ROLE.replace("[edit-code]", "[redesign-plan]"), encoding="utf-8")
    assert "disallowedTools" not in fields(claude_agents.render(role))


def test_any_change_to_a_role_makes_its_file_out_of_date(role, tmp_path):
    before = claude_agents.generate(role.parents[1])
    (tmp_path / "rr-checker.md").write_text(before["rr-checker.md"].replace("\n", "\r\n"), encoding="utf-8", newline="")
    assert claude_agents.compare(tmp_path, before) == {"rr-checker.md": "current"}
    role.write_text(ROLE.replace("never edits", "never writes"), encoding="utf-8")
    assert claude_agents.compare(tmp_path, claude_agents.generate(role.parents[1])) == {"rr-checker.md": "changed"}


def test_an_organization_previews_before_writing(role, tmp_path, monkeypatch, capsys):
    from pipeline import org_context

    manifest = type("Manifest", (), {"active_roles": ["role-checker"]})
    (role.parent / "role-idle.md").write_text(ROLE.replace("role-checker", "role-idle"), encoding="utf-8")
    monkeypatch.setattr(org_context, "resolve_org", lambda root, org: type("Org", (), {
        "knowledge_dir": role.parents[1], "manifest": manifest}))
    project = tmp_path / "project"
    project.mkdir()
    agents, command = project / ".claude" / "agents", ["--org", "acme", "--project", str(project)]
    assert claude_agents.main(command) == 0 and "new  rr-checker.md" in capsys.readouterr().out and not agents.exists()
    assert claude_agents.main([*command, "--write"]) == 0
    assert [path.name for path in agents.iterdir()] == ["rr-checker.md"]
    # A file with the same name that a person wrote is kept, and so is every other file.
    (agents / "rr-checker.md").write_text("mine", encoding="utf-8")
    assert claude_agents.main([*command, "--write"]) == 1 and (agents / "rr-checker.md").read_text(encoding="utf-8") == "mine"
    assert claude_agents.main(["--org", "acme", "--plugin", "--write"]) == 1


@pytest.mark.parametrize(("kind", "role_id"), [
    ("rr-tester", "role-tester"), ("realityrode:rr-security-reviewer", "role-security-reviewer"),
    ("tester", None), ("my-rr-tester", None), ("rr-", None), ("rr-Tester", None),
])
def test_only_generated_names_choose_a_role(kind, role_id):
    assert claude_agents.role_of(kind) == role_id


def test_an_agent_gets_exactly_its_role(host):  # noqa: F811
    host.prompt()
    # Its text alone suggests another role: "security-reviewer" also contains "reviewer".
    for number, name in enumerate(("security-reviewer", "implementer", "monitor")):
        reply = host.fire("SubagentStart", agent_id=f"a{number}", agent_type=f"realityrode:rr-{name}")
        assert host.session(f"{SESSION}-a{number}")["role_id"] == f"role-{name}"
        assert f"role-{name}" in reply["hookSpecificOutput"]["additionalContext"]


def test_an_agent_without_its_role_may_not_edit(host):  # noqa: F811
    host.prompt()
    reply = host.fire("SubagentStart", agent_type="rr-gone")
    assert "role-gone" in reply["systemMessage"]
    child = host.fire("PreToolUse", sample="PreToolUse.subagent")
    assert child["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_an_implementer_and_a_reviewer_leave_linked_records(host):  # noqa: F811
    host.prompt()
    for name in ("implementer", "reviewer"):
        host.fire("SubagentStart", agent_id=name, agent_type=f"realityrode:rr-{name}")
        host.fire("PostToolUse", agent_id=name, tool_name="Read", tool_use_id=name, tool_input={"file_path": "a.py"})
        host.fire("SubagentStop", agent_id=name)
    assert [row["role_id"] for row in host.runs()] == ["role-implementer", "role-reviewer"]
    assert {host.session(f"{SESSION}-{name}")["workflow_run_id"] for name in ("implementer", "reviewer")} == {SESSION}
