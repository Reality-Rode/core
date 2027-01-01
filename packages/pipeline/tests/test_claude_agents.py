"""Agent files for Claude Code: content, freshness, previews and the role an agent gets."""
import os
from pathlib import Path
import shutil
import subprocess
import tomllib

import pytest
import yaml

from pipeline import claude_agents
from pipeline.claude_hook import Adapter, HookError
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


@pytest.mark.parametrize(("old", "new"), [
    ("5-6#high", "5-6#extreme"), ("5-6#high", "5-6:"), ("5-6#high", "5 6"), ("[edit-code]", "edit-code"),
])
def test_an_unusable_role_is_refused(role, old, new):
    role.write_text(ROLE.replace("anthropic/claude-opus-" + old, f'"anthropic/claude-opus-{new}"').replace(
        *(("forbidden: " + old, "forbidden: " + new) if old == "[edit-code]" else ("", ""))), encoding="utf-8")
    with pytest.raises(ValueError, match="role-checker"):
        claude_agents.render(role)


def test_a_long_context_model_and_control_characters(role):
    role.write_text(ROLE.replace("claude-opus-5-6#high", "opus[1m]").replace("The checker", "The\x7f checker"), encoding="utf-8")
    found = fields(claude_agents.render(role))
    assert found["model"] == "opus[1m]" and "effort" not in found and "\x7f" not in found["description"]


def test_a_role_becomes_a_codex_agent(role):
    role.write_text(ROLE.replace("model_hints:", 'model_hints:\n  openai: openai/gpt-x#medium').replace("a list:", "a\\x7flist:"),
                    encoding="utf-8")  # TOML does not allow this character.
    content = claude_agents.render(role, "codex")
    agent = tomllib.loads(content)
    assert claude_agents._ours(content) and claude_agents.role_of(agent["name"]) == "role-checker"
    assert (agent["model"], agent["model_reasoning_effort"]) == ("gpt-x", "medium")
    assert agent["description"] == 'RealityRode role role-checker. The checker "reads" the change: nothing else.'
    assert agent["developer_instructions"] in claude_agents.render(role) and "a list:" in agent["developer_instructions"]
    role.write_text(role.read_text(encoding="utf-8").replace("gpt-x#medium", "gpt-x#max"), encoding="utf-8")
    with pytest.raises(ValueError, match="Codex can't use"):
        claude_agents.render(role, "codex")


def test_a_grok_build_agent_lacks_its_edit_tools(role):
    content = claude_agents.render(role, "grok-build")
    assert "disallowedTools: write, search_replace, hashline_edit" in content and "opus" not in content


def test_every_role_has_a_codex_agent_with_a_preview(tmp_path, capsys):
    command = ["--app=codex", "--project", str(tmp_path)]
    folder = tmp_path / ".codex" / "agents"
    assert claude_agents.main(command) == 0 and not folder.exists()
    assert claude_agents.main([*command, "--write"]) == 0
    agents = {path.stem: tomllib.loads(path.read_text(encoding="utf-8")) for path in folder.iterdir()}
    assert len(agents) == 8 and all(agent["name"] == name and agent["model"] for name, agent in agents.items())
    (folder / "rr-old.toml").write_text((folder / "rr-tester.toml").read_text(encoding="utf-8"), encoding="utf-8")
    capsys.readouterr()
    assert claude_agents.main(command) == 0
    out = capsys.readouterr().out
    assert out.count("current") == 8 and "role removed  rr-old.toml" in out
    assert claude_agents.main(["--app=codex", "--plugin"]) == 1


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
    # A file with the same name that a person wrote is kept, even if it mentions the generator.
    mine = "---\nname: rr-checker\n---\n# Generated by RealityRode from memory\n"
    (agents / "rr-checker.md").write_text(mine, encoding="utf-8")
    (agents / "rr-other.md").write_bytes(b"\xff")
    assert claude_agents.main([*command, "--write"]) == 1 and (agents / "rr-checker.md").read_text(encoding="utf-8") == mine
    assert claude_agents.main(["--org", "acme", "--plugin", "--write"]) == 1


@pytest.mark.parametrize(("kind", "role_id"), [
    ("rr-tester", "role-tester"), ("realityrode:rr-security-reviewer", "role-security-reviewer"),
    ("tester", None), ("my-rr-tester", None), ("rr-", None), ("rr-Tester", None),
])
def test_only_generated_names_choose_a_role(kind, role_id):
    assert claude_agents.role_of(kind) == role_id


def test_links_out_of_the_project_are_refused(tmp_path):
    project, outside = tmp_path / "project", tmp_path / "outside"
    (project / ".claude").mkdir(parents=True)
    outside.mkdir()
    if os.name == "nt":  # A junction needs no special rights.
        subprocess.run(["cmd", "/c", "mklink", "/J", str(project / ".claude" / "agents"), str(outside)], check=True, capture_output=True)
    else:
        (project / ".claude" / "agents").symlink_to(outside)
    assert claude_agents.main(["--project", str(project), "--write"]) == 1 and list(outside.iterdir()) == []


@pytest.fixture
def auditor(host, tmp_path, monkeypatch):  # noqa: F811
    """Add a read-only role, and make every text suggest the implementer."""
    admit = Adapter.admit
    monkeypatch.setattr(Adapter, "admit", lambda self, key, state, label, text, *role, **options: admit(
        self, key, state, label, "Implement the form", *role, **options))
    knowledge = tmp_path / "own knowledge"
    shutil.copytree(KNOWLEDGE, knowledge)
    (knowledge / "roles" / "role-code-auditor.md").write_text(ROLE.replace("role-checker", "role-code-auditor"), encoding="utf-8")
    host.knowledge = knowledge
    host.prompt()

    def edit():
        reply = host.fire("PreToolUse", sample="PreToolUse.subagent")
        return reply.get("hookSpecificOutput", {}).get("permissionDecision")
    host.agent_edit = edit
    return host


def test_an_agent_gets_the_role_in_its_name(auditor):
    auditor.fire("SubagentStart", agent_id="other", agent_type="code-auditor")
    assert auditor.session(f"{SESSION}-other")["role_id"] == "role-implementer"  # What the text alone gives.
    reply = auditor.fire("SubagentStart", agent_type="realityrode:rr-code-auditor")
    assert auditor.session(CHILD)["role_id"] == "role-code-auditor" and auditor.agent_edit() == "deny"
    assert "role-code-auditor" in reply["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("problem", [HookError, KeyboardInterrupt])
def test_an_interrupted_start_never_leaves_another_role(auditor, monkeypatch, problem):
    def stop(*args):
        raise problem("stopped")

    with monkeypatch.context() as patch:
        patch.setattr(Adapter, "switch", stop)
        try:
            auditor.fire("SubagentStart", agent_type="rr-code-auditor")
        except KeyboardInterrupt:
            pass
        assert auditor.session(CHILD)["role_id"] == "role-implementer" and auditor.agent_edit() == "deny"
        # The same agent can start again.
        try:
            auditor.fire("SubagentStart", agent_type="rr-code-auditor")
        except KeyboardInterrupt:
            pass
        assert auditor.agent_edit() == "deny"
    auditor.fire("SubagentStart", agent_type="rr-code-auditor")
    assert auditor.session(CHILD)["role_id"] == "role-code-auditor" and auditor.agent_edit() == "deny"


def test_a_known_session_still_gets_its_role(auditor):
    auditor.fire("SubagentStart", agent_type="code-auditor")
    shutil.rmtree(auditor.data / "claude-sessions" / CHILD)
    auditor.fire("SubagentStart", agent_type="rr-code-auditor")
    assert auditor.session(CHILD)["role_id"] == "role-code-auditor"


def test_an_agent_without_its_role_may_not_edit(auditor):
    for _ in range(2):
        reply = auditor.fire("SubagentStart", agent_type="rr-implementer-lead")
        assert "role-implementer-lead" in reply["systemMessage"]
        assert auditor.session(CHILD)["role_id"] == "role-implementer" and auditor.agent_edit() == "deny"


def test_an_implementer_and_a_reviewer_leave_linked_records(host):  # noqa: F811
    host.prompt()
    for name in ("implementer", "reviewer"):
        host.fire("SubagentStart", agent_id=name, agent_type=f"realityrode:rr-{name}")
        host.fire("PostToolUse", agent_id=name, tool_name="Read", tool_use_id=name, tool_input={"file_path": "a.py"})
        host.fire("SubagentStop", agent_id=name)
    assert [row["role_id"] for row in host.runs()] == ["role-implementer", "role-reviewer"]
    assert {host.session(f"{SESSION}-{name}")["workflow_run_id"] for name in ("implementer", "reviewer")} == {SESSION}


def test_dashes_in_a_role_field_keep_its_agent_read_only():
    source = "---\nid: role-checker\ntype: role\ndescription: Checks --- then reports\nforbidden: [edit-code]\n---\n\nYou check the work.\n"
    plain = source.replace(" --- ", " ")
    assert claude_agents.describe(source)[1:] == claude_agents.describe(plain)[1:]
