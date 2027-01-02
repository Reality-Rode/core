"""An owner's choice of provider for a role is checked when work starts, and recorded."""
from contextlib import contextmanager
import json
import shutil

import pytest
import yaml
from knowledge.provider_preferences import ALIASES, normalize

from pipeline import authoring, injector, provider_preference, session_hook
from pipeline.claude_hook import Adapter
from pipeline.codex_provider import CodexProvider
from pipeline.organization_manager import manager_request
from pipeline.provider_preference import managed_step
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_spec import WorkflowContractError
from test_codex_provider import FakeAppServer, completed, item
from test_claude_hook import SESSION, context, host  # noqa: F401
from test_organization_manager import approve, install, scope  # noqa: F401
from test_team_admission import _document, artist_project, harness  # noqa: F401
from test_workflow_access import _fixture as _managed_organization
from test_workflow_controller import FixtureConnection, managed, submit  # noqa: F401

SMALL = {"use": ["xai"], "max_files": 2}


@pytest.mark.parametrize("value,message", [
    ("xai", "list of"), ([{"use": "xai"}], "needs a `use` list"), ([{"use": []}], "needs a `use` list"),
    ([{"use": ["acme/model"]}], "Unknown provider"), ([{"use": ["xai/"]}], "Badly formed"),
    ([{"use": ["xai/grok 4"]}], "Badly formed"), ([{"use": ["xai/grok#fast"]}], "Badly formed"),
    ([{"use": ["xai/a---b"]}], "Badly formed"), ([{"use": ["xai/grok-"]}], "Badly formed"),
    ([{"use": ["codex", "openai/gpt-x"]}], "once"), ([{"use": ["xai"], "enforce": True}], "can have only"),
    ([{"use": ["xai"]}, SMALL], "must be the last"), ([SMALL, {"use": ["xai"], "max_files": 1}], "smallest"),
    ([{"use": ["xai"], "max_files": 0}], "max_files"), ([{"use": ["xai"], "max_files": True}], "max_files"),
    ([{"use": ["xai"], "require": "yes"}], "true or false"), ([{"use": ["xai"], "require": 1}], "true or false"),
    ([{"use": ["xai"], "reason": "a\nb"}], "one line"), ([{"use": ["xai"], "decided": "soon"}], "date"),
])
def test_a_faulty_preference_is_refused_with_its_reason(value, message):
    with pytest.raises(ValueError, match=message):
        normalize(value)


def test_names_for_one_provider_match():
    assert normalize([{"use": ["Grok/grok-4.7#high", "claude", "codex"]}])[0]["use"] == ["xai/grok-4.7#high", "anthropic", "openai"]
    assert ALIASES == injector._PROVIDER_ALIASES


@pytest.mark.parametrize("assigned,count", [
    (None, None), ([], None), (["a.py", "./a.py", "b/c.py"], 2), (["src/"], None), (["src"], None), (["*.py"], None),
    (["folder.d"], None), (["Makefile"], 1), ([".github"], None),
])
def test_only_named_files_give_a_size(tmp_path, assigned, count):
    (tmp_path / "folder.d").mkdir()
    (tmp_path / "Makefile").write_text("", encoding="utf-8")
    assert provider_preference.file_count(assigned, tmp_path) == count


@pytest.fixture
def work(harness):  # noqa: F811
    root, cli = harness
    knowledge = root / "knowledge"

    def prefer(role, *rules, **fields):
        _document(knowledge, role, "role", **({"provider_preferences": list(rules)} if rules else {}), **fields)

    for role in ("role-coder", "role-reviewer"):
        prefer(role)
    _document(knowledge, "feature-delivery", "workflow", steps=["role-coder", "role-reviewer"], rework_roles=["role-reviewer"],
              rework_target="role-coder")
    return cli, prefer


def start(cli, session, provider, *options, ok=True):
    return cli("admit", "--session", session, "--task", "Do the work", *(["--provider", provider] if provider else []), *options, ok=ok)


def test_roles_without_a_preference_are_unchanged(work):
    cli, _ = work
    reply = start(cli, "a", "claude")
    assert not {"provider_preference", "other_providers"} & reply.keys() and "rovider" not in reply["pack_text"]
    assert "provider_preference" not in cli("record", "--session", "a", "--actions", "read_file")


def test_a_difference_warns_and_is_recorded(work):
    cli, prefer = work
    prefer("role-coder", {"use": ["xai/grok-4.7#high", "openai"], "reason": "Cheaper", "decided": "2026-12-31"})
    reply = start(cli, "a", "claude-code")
    assert reply["provider_preference"]["status"] == "different"
    assert "The owner prefers xai/grok-4.7#high for any job by role-coder. This session runs on anthropic. Reason: Cheaper" in reply["pack_text"]
    row = cli("record", "--session", "a", "--actions", "read_file", "--outcome", "passed")
    assert row["passed"] and row["provider_preference"]["status"] == "different" and "runs on anthropic" in row["reason"]
    assert row["provider_preference"]["models"] == ["unknown"]

    other = start(cli, "b", "codex")
    assert other["provider_preference"]["status"] == "alternative"
    preferred = start(cli, "c", "grok")
    assert (preferred["provider_preference"]["status"], preferred["model_hint"], preferred["model_hint_source"]) == (
        "followed", "xai/grok-4.7#high", "preference")
    assert "## Provider preference" not in preferred["pack_text"]
    # The host did not say which model it used.
    assert cli("record", "--session", "c", "--actions", "read_file")["provider_preference"]["status"] == "unknown"


def test_a_required_provider_refuses_others_until_the_owner_allows_one(work, monkeypatch):
    cli, prefer = work
    prefer("role-coder", {"use": ["xai"], "require": True})
    refused = start(cli, "a", "claude", ok=False)
    assert "The owner requires xai for any job by role-coder" in refused["error"] and "--provider-exception" in refused["error"]
    assert "missing session" in cli("show", "--session", "a", ok=False)["error"]
    assert "did not name its provider" in start(cli, "a", None, ok=False)["error"]
    assert start(cli, "b", "xai")["provider_preference"]["status"] == "followed"
    allowed = start(cli, "a", "claude", "--provider-exception", "Grok is offline")
    assert allowed["provider_preference"]["exception"] == "Grok is offline"
    # Repeating the admission keeps the exception that the step started with.
    assert start(cli, "a", "claude")["provider_preference"]["status"] == "exception"
    assert cli("record", "--session", "a", "--actions", "read_file")["provider_preference"]["exception"] == "Grok is offline"
    monkeypatch.setenv(provider_preference.EXCEPTION_VARIABLE, "Trial week")
    assert start(cli, "c", "claude")["provider_preference"]["exception"] == "Trial week"


def test_handoff_switch_and_rework_check_the_next_role(work):
    cli, prefer = work
    prefer("role-reviewer", {"use": ["grok"], "require": True})
    first = start(cli, "a", "claude")
    assert first["other_providers"] == {"role-reviewer": "xai for any job (required)"}
    assert "## Providers for other roles\nThe owner chose these providers:\n- role-reviewer: xai" in first["pack_text"]
    assert "other_providers" not in start(cli, "b", "xai")
    for command in (["handoff", "--text", "Done"], ["switch", "--role", "role-reviewer"]):
        assert "requires xai" in cli(command[0], "--session", "a", *command[1:], ok=False)["error"]
        assert cli("show", "--session", "a")["role_id"] == "role-coder"
    assert cli("handoff", "--session", "a", "--text", "Done", "--provider", "xai")["role_id"] == "role-reviewer"
    prefer("role-coder", {"use": ["openai"], "require": True})
    assert "requires openai" in cli("rework", "--session", "a", "--reason", "Fix it", ok=False)["error"]
    reply = cli("rework", "--session", "a", "--reason", "Fix it", "--provider-exception", "Allowed once")
    assert reply["role_id"] == "role-coder" and reply["provider_preference"]["status"] == "exception"


def test_small_and_large_jobs_can_differ(work):
    cli, prefer = work
    prefer("role-coder", {**SMALL, "require": True}, {"use": ["anthropic"]})
    small = start(cli, "small", "claude", "--assigned-paths", "a.py,b.py", ok=False)
    assert "jobs of at most 2 files" in small["error"]
    assert start(cli, "large", "claude", "--assigned-paths", "a.py,b.py,c.py")["provider_preference"]["job"] == "any job"
    unsure = start(cli, "unsure", "claude")["provider_preference"]
    assert unsure["status"] == "followed" and "size of this job is not known" in unsure["note"]
    prefer("role-coder", {**SMALL, "require": True})
    assert start(cli, "only", "claude")["provider_preference"]["status"] == "unknown-size"
    assert "provider_preference" not in start(cli, "big", "claude", "--assigned-paths", "a.py,b.py,c.py")


def test_a_change_applies_from_the_next_task(work):
    cli, prefer = work
    start(cli, "a", "claude")
    prefer("role-coder", {"use": ["xai"], "require": True})
    assert "provider_preference" not in start(cli, "a", "claude")
    start(cli, "b", "claude", ok=False)


def test_a_faulty_live_role_is_reported_and_still_works(work):
    cli, prefer = work
    prefer("role-coder", {"use": ["acme"]})
    reply = start(cli, "a", "claude")
    assert reply["provider_preference"]["status"] == "invalid" and "Unknown provider" in reply["pack_text"]


def test_a_suggested_role_names_its_provider(work):
    cli, prefer = work
    prefer("role-reviewer", {"use": ["xai"]}, routing_keywords=["review"])
    assert cli("suggest-role", "--task", "Assign role-reviewer")["preferred_provider"] == "xai for any job"


@pytest.mark.parametrize("models,status", [
    (["grok-4.7"], "followed"), (["grok-4.7-20261201"], "followed"), (["grok-4.7-fast"], "different"), ([], "unknown")])
def test_the_measured_model_decides(models, status):
    found = provider_preference.check(normalize([{"use": ["xai/grok-4.7#high"]}]), "role-a", "xai")
    assert provider_preference.outcome(found, models)["status"] == status


def test_a_role_that_is_replaced_at_once_is_not_refused(work):
    cli, prefer = work
    prefer("role-coder", {"use": ["xai"], "require": True})
    start(cli, "a", "claude", "--next-role", "role-coder", ok=False)
    assert start(cli, "a", "claude", "--next-role", "role-reviewer")["role_id"] == "role-coder"
    reply = cli("switch", "--session", "a", "--role", "role-reviewer", "--provider", "claude")
    assert reply["role_id"] == "role-reviewer" and "provider_preference" not in reply


def test_an_agent_is_checked_for_its_own_role(host):  # noqa: F811
    host.knowledge = shutil.copytree(host.knowledge, host.project.parent / "knowledge")
    path = next(host.knowledge.rglob("role-reviewer.md"))
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: role\n", "type: role\nprovider_preferences:\n  - use: [xai]\n    require: true\n", 1), encoding="utf-8")
    host.prompt("Plan the next release")
    # The reviewer agent is refused, and may not edit. The planner agent starts, although its text asks for a review.
    started = host.fire("SubagentStart", agent_id="one", agent_type="realityrode:rr-planner")
    assert "RealityRode is active" in context(started)
    refused = host.fire("SubagentStart", agent_id="two", agent_type="realityrode:rr-reviewer")
    assert "requires xai" in context(refused)
    denied = host.fire("PreToolUse", agent_id="two", tool_name="Edit", tool_input={"file_path": "a.py"})
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"


def request(scope, **payload):  # noqa: F811
    return manager_request(scope[0], scope[1], "sample-session", "prefer", payload)


def test_one_decision_is_staged_for_every_role(scope):  # noqa: F811
    org = scope[0]
    manifest = yaml.safe_load((org.org_root / "org.yaml").read_text(encoding="utf-8"))
    manifest["active_roles"].append("role-reviewer")
    manifest["teams"][0]["role_ids"].append("role-reviewer")
    (org.org_root / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    install(org.knowledge_dir, "role", "role-reviewer", model_hint="xai/grok-4.7#high")
    from pipeline.org_context import resolve_org
    from pipeline.team_directories import match_team

    org = resolve_org(org.code_root, "sample")
    scope = org, match_team(org.code_root, scope[1].directory), scope[2]
    reviewer = next(org.knowledge_dir.rglob("role-reviewer.md"))
    reviewer.write_bytes(reviewer.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    before = {path: path.read_bytes() for path in org.knowledge_dir.rglob("*.md")}
    roles = {"role-reviewer": [{"use": ["grok"]}], "role-engineer": [{"use": ["grok"], "max_files": 3, "decided": "2026-12-31"}]}

    assert request(scope, roles=roles, summary="x" * 290)["ok"]
    shown = request(scope, roles=roles, summary="Grok does reviews and small jobs")
    assert not shown["staged"] and all("xai" in json.dumps(item["diffs"]) for item in shown["roles"])
    assert not (org.knowledge_dir / "proposals").exists()
    with pytest.raises(ValueError, match="Unknown provider"):
        request(scope, roles={**roles, "role-reviewer": [{"use": ["acme"]}]}, stage=True)
    with pytest.raises(ValueError, match="unavailable"):
        request(scope, roles={**roles, "role-private": [{"use": ["xai"]}]}, stage=True)
    assert not (org.knowledge_dir / "proposals").exists()

    staged = request(scope, roles=roles, summary="Grok does reviews and small jobs", stage=True)
    assert [item["proposal"]["target_id"] for item in staged["roles"]] == ["role-engineer", "role-reviewer"]
    assert "same decision: role-reviewer" in staged["roles"][0]["proposal"]["summary"]
    assert before == {path: path.read_bytes() for path in before}
    for item in staged["roles"]:
        approve(org, item["proposal"]["id"])
    pack = injector.build_pack(org.knowledge_dir, "role-reviewer", "Review", provider="xai")
    assert pack["provider_preferences"][0]["use"] == ["xai"] and pack["model_hint"] == "xai/grok-4.7#high"
    with pytest.raises(ValueError, match="already"):
        request(scope, roles={"role-reviewer": [{"use": ["xai"]}]})
    removed = request(scope, roles={"role-reviewer": []}, stage=True)
    approve(org, removed["roles"][0]["proposal"]["id"])
    path = next(path for path in before if path.stem == "role-reviewer")
    assert path.read_bytes() == before[path]


def test_a_decision_is_staged_whole_or_not_at_all(scope, monkeypatch):  # noqa: F811
    org = scope[0]
    real, calls = authoring.stage_proposal, []

    def stage(**fields):
        calls.append(fields["target_id"])
        if len(calls) == 2:
            raise OSError("disk full")
        return real(**fields)

    monkeypatch.setattr(authoring, "stage_proposal", stage)
    monkeypatch.setattr("pipeline.organization_manager._target", _both(org))
    with pytest.raises(OSError):
        request(scope, roles={"role-engineer": [{"use": ["xai"]}], "role-private": [{"use": ["xai"]}]}, stage=True)
    assert [item["status"] for item in authoring.list_proposals(org.knowledge_dir)] == ["discarded"]


def _both(org):
    """Let the test edit a second role that belongs to another team."""
    from pipeline import organization_manager

    real = organization_manager._target

    def target(current, route, kind, target_id, *, edit):
        if target_id != "role-private":
            return real(current, route, kind, target_id, edit=edit)
        docs = {doc["id"]: doc for doc in organization_manager.discover_active_docs(org.knowledge_dir)}
        return docs[target_id], docs[target_id]["path"], docs, set(docs), set()

    return target


def test_other_lines_of_the_role_stay(tmp_path):
    from pipeline.organization_manager import _with_preferences

    text = "---\nid: role-a  # kept\nprovider_preferences:\n  - use: [xai]\ntags: [b, a]\n---\n\nBody --- text\n"
    changed = _with_preferences(text, normalize([{"use": ["codex"]}]))
    assert changed == "---\nid: role-a  # kept\ntags: [b, a]\nprovider_preferences:\n- use:\n  - openai\n---\n\nBody --- text\n"
    assert _with_preferences(changed, []) == "---\nid: role-a  # kept\ntags: [b, a]\n---\n\nBody --- text\n"


@pytest.mark.parametrize("text,expected", [
    ("Organization Manager, send Grok the code reviews and small coding jobs", True),
    ("Organization Manager, change the model preferences for the reviewer role", True),
    ("Organization Manager, update the reviewer role to prefer Grok", True),
    ("Organization Manager, give all code reviews to Codex", True),
    ("Organization Manager, please use Claude for the planning", True),
    ("Organization Manager, let Grok do the small coding jobs", True),
    ("Organization Manager, use Claude to fix the login bug", False),
    ("Organization Manager, send the release notes to the team", False),
    ("Organization Manager, do not send Grok the code reviews", False),
    ("Organization Manager, Grok should do the code reviews", True),
    ("Organization Manager, stop using Grok for code reviews", True),
    ("Organization Manager, send the design changes to Google Docs", False),
    ("Organization Manager, send Grok docs changes", True),
    ("Organization Manager, send " + " " * 50_000, False),
    ("Send Grok the code reviews and small coding jobs", False),
])
def test_a_provider_decision_reaches_the_organization_manager(text, expected):
    from pipeline.manager_session import requests_management

    assert requests_management(text) is expected


def test_generated_agents_use_the_preferred_model():
    role = {"model_hints": {"anthropic": "anthropic/old"}, "provider_preferences": [{"use": ["xai", "anthropic/new#high"]}]}
    assert injector.resolve_model_hint(role, "claude") == "anthropic/new#high"
    assert injector.resolve_model_hint({**role, "provider_preferences": [{"use": ["xai"]}]}, "claude") == "anthropic/old"


def test_a_reason_cannot_cut_the_role_short():
    with pytest.raises(ValueError, match="without ---"):
        normalize([{"use": ["xai"], "reason": "Cost: low --- see notes"}])


def test_an_exception_covers_an_unnamed_provider(work):
    cli, prefer = work
    prefer("role-coder", {"use": ["xai"], "require": True})
    assert start(cli, "a", None, "--provider-exception", "Allowed")["provider_preference"]["status"] == "exception"


def test_a_refused_role_cannot_be_resumed(work):
    cli, prefer = work
    for role in ("role-coder", "role-reviewer"):
        prefer(role, {"use": ["xai"], "require": True})
    start(cli, "a", "claude", "--next-role", "role-reviewer")
    cli("switch", "--session", "a", "--role", "role-reviewer", ok=False)
    assert "requires xai" in start(cli, "a", "claude", ok=False)["error"]
    assert start(cli, "a", "claude", "--provider-exception", "Allowed")["provider_preference"]["status"] == "exception"


def test_a_refused_fallback_role_may_not_edit(host):  # noqa: F811
    host.prompt()
    host.knowledge = shutil.copytree(host.knowledge, host.project.parent / "knowledge")
    for path in (host.knowledge / "roles").glob("role-*.md"):
        path.write_text(path.read_text(encoding="utf-8").replace(
            "type: role\n", "type: role\nprovider_preferences:\n  - use: [xai]\n    require: true\n", 1), encoding="utf-8")
    for _ in range(2):
        reply = host.fire("SubagentStart", agent_id="one", agent_type="general-purpose")
        assert "requires xai" in context(reply)
    denied = host.fire("PreToolUse", agent_id="one", tool_name="Edit", tool_input={"file_path": "a.py"})
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_studio_session_is_checked_when_its_provider_changes(artist_project):  # noqa: F811
    cli, org, _ = artist_project
    path = next((org / "knowledge").rglob("role-producer.md"))
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: role\n", "type: role\nprovider_preferences:\n  - use: [xai]\n    require: true\n", 1), encoding="utf-8")
    start(cli, "b", "claude", "--next-role", "role-reviewer", ok=False)
    assert start(cli, "a", "xai")["provider_preference"]["status"] == "followed"
    assert "requires xai" in start(cli, "a", "claude", ok=False)["error"]
    moved = start(cli, "a", "claude", "--provider-exception", "Allowed")
    assert (moved["provider"], moved["provider_preference"]["status"]) == ("anthropic", "exception")


def test_only_the_conversation_decides_the_model(monkeypatch):
    from pipeline import claude_usage

    request = {"agent": None, "at": 2.0, "conversation": True, "model": "claude-opus-5-6"}
    monkeypatch.setattr(claude_usage, "requests", lambda *_: [
        request, {**request, "conversation": False, "model": "claude-haiku-5-5"}, {**request, "at": 0.5, "model": "earlier"}])
    state = {"meter": {"source": claude_usage.SOURCE}, "claude_usage": {"session": "s", "agent": None, "since": 1.0}}
    assert provider_preference.measured_models(state, None) == ["claude-opus-5-6"]
    for wanted, status in (("opus", "followed"), ("claude-opus-5-6[1m]", "followed"), ("claude-opus-5-6-20261101", "followed"), ("sonnet", "different")):
        found = provider_preference.check(normalize([{"use": [f"anthropic/{wanted}"]}]), "role-a", "anthropic")
        assert provider_preference.outcome(found, ["claude-opus-5-6"])["status"] == status


def test_comments_around_the_preference_stay():
    from pipeline.organization_manager import _with_preferences

    text = "---\nid: role-a\nprovider_preferences:\n  - use: [xai]\n# keep: why tags\ntags: [a]\n---\nBody\n"
    assert _with_preferences(text, []) == "---\nid: role-a\n# keep: why tags\ntags: [a]\n---\nBody\n"
    flow = "---\nid: role-a\nprovider_preferences: [{use: [xai]}]\n# last\n---\nBody\n"
    assert _with_preferences(flow, []) == "---\nid: role-a\n# last\n---\nBody\n"


def test_an_agent_recovers_its_role_after_a_failed_switch(host, monkeypatch):  # noqa: F811
    from pipeline.claude_hook import Adapter, HookError

    host.prompt("Plan the next release")
    host.knowledge = shutil.copytree(host.knowledge, host.project.parent / "knowledge")
    path = next(host.knowledge.rglob("role-implementer.md"))
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: role\n", "type: role\nprovider_preferences:\n  - use: [xai]\n    require: true\n", 1), encoding="utf-8")
    admit = Adapter.admit
    monkeypatch.setattr(Adapter, "admit", lambda self, key, state, label, text, *role, **options: admit(
        self, key, state, label, "Implement the form", *role, **options))

    def busy(*_):
        raise HookError("lock busy")

    with monkeypatch.context() as patch:
        patch.setattr(Adapter, "switch", busy)
        assert "lock busy" in context(host.fire("SubagentStart", agent_id="one", agent_type="rr-reviewer"))
    assert "role-reviewer" in context(host.fire("SubagentStart", agent_id="one", agent_type="rr-reviewer"))


def _prefer(path, *rules):
    source = path.read_text(encoding="utf-8")
    path.write_text(source.replace("\n---", f"\nprovider_preferences: {json.dumps(rules)}\n---", 1), encoding="utf-8")


def test_a_managed_step_checks_the_preference_before_it_uses_an_attempt(managed, monkeypatch):
    controller, paths, _ = managed
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    _prefer(paths["knowledge_dir"] / "role-next.md", {"use": ["anthropic/claude-opus-5-6"], "require": True, "reason": "Best reviews"})
    shown = controller.preview("implement managed", "managed")
    assert shown["provider_preferences"] == {"role-next": "anthropic/claude-opus-5-6 for any job (required)"}
    run = controller.start("live", "implement managed", "managed")
    mock = provider_binding("default", "mock")
    first = controller.dispatch("live", expected_version=run["version"], provider=mock)
    assert "provider_preference" not in first
    done = submit(controller, first["assignment"], "verified")
    codex, claude = (provider_binding("default", name, model) for name, model in (
        ("codex-local", "fixture"), ("claude-local", "claude-sonnet-5-6")))
    controller.codex_connection = lambda binding: pytest.fail("The provider was opened")
    with pytest.raises(WorkflowContractError, match="^REFUSE_PROVIDER_PREFERENCE: .*Best reviews.*--provider claude-local"):
        controller.dispatch("live", expected_version=done["version"], provider=codex)
    state = controller.inspect("live")
    assert (state["version"], state["attempts"]) == (done["version"], {"first": 1})

    reject = {
        "submission_id": done["submission_id"], "affected_artifact_id": "first", "category": "fixture_failure",
        "finding_ids": ["F-1"], "failed_check": "fixture", "expected": "match", "observed": "mismatch",
        "evidence_digest": "sha256:" + "a" * 64, "acceptance_conditions": ["match"],
    }
    controller.codex_connection = lambda binding: FixtureConnection(
        lambda: {"action": "reject", "submit": None, "reject": reject, "message": None})
    result = controller.dispatch("live", expected_version=done["version"], provider=codex,
                                 provider_exception="Claude is out of usage")
    found = result["provider_preference"]
    assert (found["status"], found["exception"], found["models"]) == ("exception", "Claude is out of usage", ["fixture"])
    assert "This step runs on openai as an exception" in found["note"]
    saved = [event["data"].get("provider_preference") for event in controller.store.list_events("live") if event["type"] == "assigned"]
    assert saved == [None, found]
    assert managed_step({"provider_preferences": normalize([{"use": ["anthropic/claude-opus-5-6"]}])}, "role-next", claude,
                        [], None)["status"] == "different"  # The right provider with another model.


def test_a_managed_run_says_when_it_cannot_use_the_required_provider(monkeypatch):
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    codex = provider_binding("default", "codex-local", "gpt")
    rules = [{"use": ["xai"], "max_files": 1, "require": True}, {"use": ["openai"]}]
    pack = {"provider_preferences": normalize(rules)}
    with pytest.raises(WorkflowContractError, match="A managed run can't use that provider"):
        managed_step(pack, "role-a", codex, ["src/a.py"], None)
    assert managed_step(pack, "role-a", codex, ["src/a.py", "src/b.py"], None)["status"] == "followed"
    assert "The size of this job is not known" in managed_step(pack, "role-a", codex, [], None)["note"]
    assert managed_step(pack, "role-a", provider_binding("default", "mock"), ["src/a.py"], None) is None


def test_the_command_line_allows_and_shows_an_exception_for_a_managed_step(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    _managed_organization(tmp_path, monkeypatch)
    _prefer(tmp_path / "knowledge" / "role-first.md", {"use": ["anthropic"], "require": True})
    monkeypatch.setattr(session_hook, "_cli_live_connection", lambda binding: FixtureConnection(lambda: 1 / 0))

    def cli(operation, *args):
        session_hook.main(["workflow", operation, "--org", "default", "--run", "one", *args])
        return json.loads(capsys.readouterr().out)

    cli("start", "--task", "Implement the fixture")
    step = ("--provider", "codex-local", "--model", "fixture", "--request-json", '{"expected_version":1}')
    assert cli("dispatch", *step)["error"].startswith("REFUSE_PROVIDER_PREFERENCE")
    assert "provider_preferences" not in cli("inspect")
    for refused in (("inspect",), ("recovery",), ("resume",), ("dispatch", "--provider", "mock")):
        assert cli(*refused, "--provider-exception", "Once")["error"].startswith("REFUSE_REQUEST")
    with pytest.raises(ZeroDivisionError):
        cli("dispatch", *step, "--provider-exception", "Allowed once")
    shown, = cli("inspect")["provider_preferences"]
    assert (shown["step_id"], shown["agent_id"]) == ("first", "role-first")
    assert (shown["step_id"], shown["attempt"], shown["status"], shown["exception"]) == ("first", 1, "exception", "Allowed once")


def _codex(answer):
    """Run Codex's own protocol up to a stand-in for its program, with the isolation check that comes first."""
    fake = FakeAppServer()

    @contextmanager
    def connection(binding):
        with CodexProvider(binding, transport_factory=lambda: fake) as client:
            client.probe(synthetic_input="fixture", timeout_seconds=5)
            fake.events = [item("agentMessage", thread_id="thread-2", phase="final_answer", text=json.dumps(answer)),
                           completed(thread_id="thread-2")]
            yield client

    return fake, connection


@pytest.mark.parametrize("rule,status", [
    ({"use": ["codex/codex-default"]}, "followed"), ({"use": ["codex/gpt-other"]}, "different"), ({"use": ["xai"]}, "different"),
    ({"use": ["xai"], "max_files": 1}, "unknown-size"), ({"use": ["nobody"], "require": True}, "invalid"),
    ({"use": ["xai"], "reason": "key sk-abcdefghijklmnop1234567890"}, "different"), (None, None),
    ({"use": ["xai"], "require": True}, "refused"),
])
def test_a_managed_step_runs_through_codex(managed, monkeypatch, rule, status):
    controller, paths, _ = managed
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    if rule:
        _prefer(paths["knowledge_dir"] / "role-first.md", rule)
    fake, controller.codex_connection = _codex({
        "action": "submit", "reject": None, "message": None,
        "submit": {"artifact_id": "first", "content": "verified", "finding_dispositions": []}})
    assert ("role-first" in controller.preview("implement managed", "managed").get("provider_preferences", {})) == bool(rule)
    controller.start("live", "implement managed", "managed")
    binding = provider_binding("default", "codex-local", "codex-default")
    if status == "refused":
        with pytest.raises(WorkflowContractError, match="^REFUSE_PROVIDER_PREFERENCE"):
            controller.dispatch("live", expected_version=1, provider=binding)
        assert fake.sent == [] and controller.inspect("live")["attempts"] == {}
        return
    result = controller.dispatch("live", expected_version=1, provider=binding)
    assert controller.inspect("live")["active_step_id"] == "next" and fake.closed
    found = result.get("provider_preference")
    assert (found and found["status"]) == status
    assert "abcdefghijklmnop" not in json.dumps([result, controller.store.list_events("live")])


def test_a_worker_is_checked_for_its_own_files(managed, monkeypatch):
    controller, paths, _ = managed
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    _prefer(paths["knowledge_dir"] / "role-first.md", {"use": ["xai"], "max_files": 1, "require": True}, {"use": ["openai"]})
    workflow = paths["knowledge_dir"] / "workflows" / "managed.md"
    spec = json.loads(workflow.read_text(encoding="utf-8").split("\n")[1])
    spec["steps"][0].update(exclusive_paths=["Makefile", "LICENSE", "README"], workers=[
        {"id": "one", "assigned_paths": ["Makefile"]}, {"id": "two", "assigned_paths": ["LICENSE", "README"]}])
    workflow.write_text(f"---\n{json.dumps(spec)}\n---\nManaged workflow.", encoding="utf-8")
    controller.start("live", "implement managed", "managed")
    codex = provider_binding("default", "codex-local", "gpt")
    for worker, message in (("one", "REFUSE_PROVIDER_PREFERENCE"), ("two", "REFUSE_TOOL_ISOLATION")):  # The second gets further.
        controller.codex_connection = lambda binding: FixtureConnection()
        with pytest.raises(WorkflowContractError, match=f"^{message}"):
            controller.dispatch("live", expected_version=1, provider=codex, worker_id=worker)
    pack = {"provider_preferences": normalize([{"use": ["xai"], "max_files": 1}, {"use": ["openai"]}])}
    assert managed_step(pack, "role-a", codex, ["src/"], None)["status"] == "followed"


def _require_xai(host, role):  # noqa: F811
    host.knowledge = shutil.copytree(host.knowledge, host.project.parent / "knowledge")
    path = next(host.knowledge.rglob(f"{role}.md"))
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: role\n", "type: role\nprovider_preferences:\n  - use: [xai]\n    require: true\n", 1), encoding="utf-8")


@pytest.mark.parametrize("assigned", [False, True])
def test_role_exception_is_checked_and_applied_only_to_its_command(host, monkeypatch, assigned):  # noqa: F811
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    _require_xai(host, "role-reviewer")
    _prefer(next(host.knowledge.rglob("role-tester.md")), {"use": ["xai"], "require": True})
    if assigned:
        host.assign("src/")
    else:
        host.prompt()
    change = ("role", "--session", SESSION, "--role", "role-reviewer")
    command = host.adapter().command(*change)
    assert "requires xai" in host.policy("Bash", command=command)[1]
    assert host.policy("Bash", command=command + " --provider-exception 'Allowed once'")[0] is None
    assert "requires xai" in host.policy("Bash", command=command)[1]
    assert host.session()["role_id"] == "role-implementer"
    code, reply = host.command(*change, "--provider-exception", "Allowed once")
    assert code == 0 and "as an exception: Allowed once" in reply.out
    assert host.session()["provider_preference"]["exception"] == "Allowed once"
    if assigned:
        assert host.session()["assigned_paths"] == ["src/"]
    assert provider_preference.given_exception(None) is None
    code, reply = host.command("role", "--session", SESSION, "--role", "role-tester")
    assert code == 1 and "requires xai" in reply.err


def test_exception_does_not_authorize_wider_edits_or_survive_a_failed_switch(host, monkeypatch):  # noqa: F811
    monkeypatch.delenv(provider_preference.EXCEPTION_VARIABLE, raising=False)
    _require_xai(host, "role-implementer")
    host.prompt("Review the login form")
    command = host.adapter().command("role", "--session", SESSION, "--role", "role-implementer")
    exception = " --provider-exception 'Allowed once'"
    assert host.policy("Bash", command=command.replace(SESSION, "another") + exception)[0] == "deny"
    assert host.policy("Bash", command=command.replace("role-implementer", "role-missing") + exception)[0] == "deny"
    assert "requires xai" in host.policy("Bash", command=command)[1]
    assert host.policy("Bash", command=command + exception)[0] == "ask"
    assert "requires xai" in host.policy("Bash", command=command)[1]
    assert host.command("role", "--session", SESSION, "--role", "role-missing",
                        "--provider-exception", "Failed attempt")[0] == 1
    assert provider_preference.given_exception(None) is None
    assert "requires xai" in host.policy("Bash", command=command)[1]
    assert host.session()["role_id"] == "role-reviewer"


@pytest.mark.parametrize("operation", ["new-task", "handoff"])
def test_explicit_exception_preserves_the_process_default(host, monkeypatch, operation):  # noqa: F811
    _require_xai(host, "role-tester")
    monkeypatch.setattr(Adapter, "agent_for", lambda self, role: None)
    monkeypatch.setenv(provider_preference.EXCEPTION_VARIABLE, "Host default")
    host.prompt()
    args = ("--task", "Run the tests") if operation == "new-task" else ("--outcome", "passed", "--text", "Test it")
    code, reply = host.command(operation, "--session", SESSION, *args, "--provider-exception", "Allowed once")
    assert code == 0 and "as an exception: Allowed once" in reply.out
    assert provider_preference.given_exception(None) == "Host default"


@pytest.mark.parametrize("command", [
    ("role", "--role", "role-reviewer"), ("role", "--role", "role-none"), ("new-task", "--task", "Review the login form"),
])
def test_a_refused_change_keeps_the_work_open_for_its_real_outcome(host, command):  # noqa: F811
    _require_xai(host, "role-reviewer")
    host.prompt()
    host.edit()
    before = host.session()
    code, output = host.command(command[0], "--session", SESSION, *command[1:])
    assert code == 1 and "the work so far is not recorded yet" in output.err
    assert host.session() == before and host.runs() == []
    assert host.command("complete", "--session", SESSION, "--outcome", "passed")[0] == 0
    [record] = host.runs()
    assert (record["outcome"], record["role_id"]) == ("passed", "role-implementer")


def test_a_refused_automatic_change_keeps_the_work_open_for_its_real_outcome(host):  # noqa: F811
    _require_xai(host, "role-implementer")
    host.prompt("hi")
    host.edit()
    before = host.session()
    assert "the work so far is not recorded yet" in context(host.prompt("Fix the total function in old.py"))
    assert host.session() == before and host.runs() == []
    assert host.command("complete", "--session", SESSION, "--outcome", "passed")[0] == 0
    [record] = host.runs()
    assert (record["outcome"], record["role_id"]) == ("passed", "role-planner")


@pytest.mark.parametrize("role,code", [("role-implementer", 1), ("role-planner", 0)])
def test_the_check_chooses_the_same_role_as_the_new_task(host, role, code):  # noqa: F811
    """Without the session of the task, the harness would take it for an agent's and choose the planner."""
    _require_xai(host, role)
    host.prompt("Review the diff")
    host.edit()
    assert host.command("new-task", "--session", SESSION, "--task", "Change the button color")[0] == code
    assert len(host.runs()) == 1 - code
    if not code:
        assert host.session(f"{SESSION}-task-2")["role_id"] == "role-implementer"


def test_a_new_task_continues_after_an_interruption(host, monkeypatch):  # noqa: F811
    host.prompt()
    host.edit()
    real = Adapter.save

    def save(self, key, state):
        if state["tasks"] == 2:
            raise OSError("interrupted")
        real(self, key, state)

    with monkeypatch.context() as patch:
        patch.setattr(Adapter, "save", save)
        assert host.command("new-task", "--session", SESSION, "--task", "Add a button")[0] == 1
    assert host.session(f"{SESSION}-task-2")
    host.edit("call-2")
    assert host.command("new-task", "--session", SESSION, "--task", "Add a button")[0] == 0


def test_a_moved_repository_is_noticed_before_the_work_is_recorded(host):  # noqa: F811
    host.git("init", "-q")
    host.git("commit", "-qm", "first", "--allow-empty")
    host.prompt()
    host.edit()
    (host.project / ".git").rename(host.project.parent / "moved")
    assert host.command("role", "--session", SESSION, "--role", "role-reviewer")[0] == 1
    assert host.runs() == []
