"""Exercise the same admission, assignment and handoff checks as the agent tools."""
import hashlib
import json
from dataclasses import replace

import pytest

from pipeline import session_hook as hook, team_directories
from pipeline.guide_library import GuideLibrary
from pipeline.guide_session import request_guide
from pipeline.org_context import resolve_org
from pipeline.workflow_access import WorkflowAccess


@pytest.fixture
def scope(tmp_path, monkeypatch):
    org = resolve_org(tmp_path)
    workflow = org.knowledge_dir / "workflows" / "import.md"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("---\nid: import\ntype: workflow\nsteps: [role-load, role-review]\n---\n")
    for role in ["role-load", "role-review"]:
        (org.knowledge_dir / f"{role}.md").write_text(
            f"---\nid: {role}\ntype: role\nrequired_ids: [unique]\n---\nLoad.")
    (org.knowledge_dir / "unique.md").write_text("---\nid: unique\ntype: policy\n---\nNo duplicates.")
    route = team_directories.TeamRoute("default", "catalog", ("import",), ("role-load", "role-review"),
                                       ("unique",), tmp_path)
    monkeypatch.setattr(team_directories, "match_team", lambda root, cwd: route)
    monkeypatch.setattr(WorkflowAccess, "shared_policies", lambda self: {})
    args = dict(knowledge_dir=org.knowledge_dir, data_dir=org.data_dir, repo=tmp_path,
                workflow_id="import", team=hook._TeamAdmission(route, (), frozenset()))
    return org, args, GuideLibrary(org.data_dir, route.team_id)


def document(name="import", links=None, body="Example"):
    return {
        "guide_id": name, "team_id": "catalog", "title": name, "owner": "team",
        "description": "Import a CSV", "links": links or [],
        "steps": [{"step_id": "check", "title": "Check", "action": "Count IDs",
                   "success_check": "Unique IDs", "failure_guidance": "Correct mapping"}],
        "sections": [{"section_id": "examples", "title": "Examples", "body": body}],
    }


def publish(lib, doc):
    saved = lib.save(doc, 0)
    lib.publish(doc["guide_id"], saved["version"])


def test_imported_material_reaches_relevant_task_without_polluting_policy_or_progress(scope):
    from knowledge.guide_import import build_guide
    from knowledge.guides import json_size

    org, args, lib = scope
    source = {"name": "production.md", "kind": "markdown", "url": "", "text": (
        "# Workspace\n1. Open the working file.\n\nUnrelated appendix marker.\n"
        "# Retopology\n1. Check the elbow loops.\n\n"
        "![Wireframe](https://example.org/loops.png)\n\n"
        "Use the amber overlay to verify joint spacing. Never overwrite the original.\n"
    )}
    doc = build_guide([source], guide_id="surface", team_id="catalog")
    draft = lib.save(doc, 0)
    task = "Review elbow loops for retopology"
    assert "guide_context" not in hook.admit_session("before", task, **args)
    lib.publish("surface", draft["version"])
    assert "guide_context" not in hook.admit_session("other", "Calculate tax liability", **args)
    response = hook.admit_session("sculpt", task, **args)
    selected = response["guide_context"]
    assert selected["guide_id"] == "surface" and selected["reason"] == "task"
    assert "elbow" in selected["step"]["action"].lower()
    assert "loops.png" in selected["reference"]["excerpt"]
    assert "Unrelated appendix marker" not in json.dumps(selected)
    assert json_size(selected) <= 8192
    assert "loops.png" not in response["pack_text"]
    assert "loops.png" not in json.dumps(hook._load_state(org.data_dir, "sculpt"))
    assignment = response["guides"]["assignment"]
    with pytest.raises(ValueError, match="No checkpoint"):
        request_guide(org, "sculpt", assignment, {"action": "resume", "guide_id": "surface"})
    ref = selected["reference"]
    page = request_guide(org, "sculpt", assignment, {"action": "read", "guide_id": "surface",
                         "section_id": ref["section_id"], "cursor": ref["cursor"]})
    assert "amber overlay" in page["section"]["body"]
    # A read pins the original revision at its first step. It never skips steps.
    again = hook.admit_session("sculpt", task, **args)["guide_context"]
    assert again["reason"] == "checkpoint"
    assert again["step"]["step_id"] == doc["steps"][0]["step_id"]
    lib.withdraw("surface", 2)
    assert "guide_context" not in hook.admit_session("sculpt", task, **args)


def test_task_match_deep_in_an_unlinked_appendix_is_not_an_instruction(scope):
    org, args, lib = scope
    doc = document(body="Source: workshop.md\n" + ("filler " * 6000)
                   + "\nUse phyllotaxis spacing in the upper canopy.")
    publish(lib, doc)
    response = hook.admit_session("trees", "Find phyllotaxis spacing", **args)
    match = response["guide_context"]
    assert match["reason"] == "task" and "step" not in match
    assert match["untrusted_reference"]
    assert match["reference"]["source"] == "Source: workshop.md"
    assert "upper canopy" in match["reference"]["excerpt"]
    read = request_guide(org, "trees", response["guides"]["assignment"], {
        "action": "read", "guide_id": match["guide_id"], "section_id": "examples",
        "cursor": match["reference"]["cursor"],
    })
    assert read["section"]["page"] > 0
    assert "phyllotaxis" in read["section"]["body"]


def test_common_words_do_not_bring_in_an_unrelated_guide(scope):
    _, args, lib = scope
    doc = document(body="Use the brush for all of the changes.")
    doc["steps"] = [{**doc["steps"][0], "title": "Review the sculpt layers",
                     "action": "Look at the changes and save them for the next step."}]
    publish(lib, doc)
    task = "Review the seat connection code for all the recent changes"
    assert "guide_context" not in hook.admit_session("code", task, **args)
    match = hook.admit_session("art", "Review the changes to the sculpt layers", **args)["guide_context"]
    assert match["step"]["title"] == "Review the sculpt layers"


def test_section_only_hit_does_not_guess_first_action(scope):
    _, args, lib = scope
    doc = document(body="Use a phyllotaxis spacing template to inspect the bearing.")
    doc["steps"] = [{**doc["steps"][0], "title": label, "action": label, "step_id": name,
                     "section_ids": ["examples"]} for name, label in
                    (("remove", "Remove guard"), ("inspect", "Inspect the bearing"))]
    publish(lib, doc)
    match = hook.admit_session("lookup", "Find phyllotaxis spacing", **args)["guide_context"]
    assert "step" not in match and "spacing template" in match["reference"]["excerpt"]
    specific = hook.admit_session("bearing", "Inspect bearing phyllotaxis spacing", **args)["guide_context"]
    assert specific["step"]["step_id"] == "inspect"


def test_optional_backend_cannot_block_policy_delivery(scope, monkeypatch):
    import sys

    _, args, _ = scope
    monkeypatch.setitem(sys.modules, "pipeline.guide_session", None)
    result = hook.admit_session("test", "import", **args)
    assert result["ok"] and "guides" not in result
    assert "No duplicates." in result["pack_text"]


def test_admission_links_and_independent_size(scope):
    org, args, lib = scope
    baseline = hook.admit_session("test", "import", **args)
    assert "guides" not in baseline
    workflow = org.knowledge_dir / "workflows" / "import.md"
    step = {"workflow_id": "import", "workflow_revision": hashlib.sha256(workflow.read_bytes()).hexdigest(),
            "position": 0, "role_id": "role-load"}
    publish(lib, document("a", [{"role_id": "role-load"}, {"policy_id": "unique"}]))
    publish(lib, document("b", [{"policy_id": "unique"}]))
    publish(lib, document("c", [step]))
    initial = hook.admit_session("test", "import", **args)
    assert initial["pack_text"] == baseline["pack_text"]
    assert [item["guide_id"] for item in initial["guides"]["items"]] == ["c", "a", "b"]
    publish(lib, document("unlinked", body="bigmanual " * 105000))
    again = hook.admit_session("test", "import", **args)
    assert again["guides"] == initial["guides"]
    assert len(json.dumps(again["guides"]).encode()) <= 1024
    reply = request_guide(org, "test", again["guides"]["assignment"], {"action": "search", "query": "bigmanual"})
    assert reply["items"][0]["guide_id"] == "unlinked"
    workflow.write_text(workflow.read_text() + "changed")
    changed = hook.admit_session("test", "import", **args)
    assert "c" not in {item["guide_id"] for item in changed["guides"]["items"]}


def test_rework_reopens_the_rejected_assignments_step(scope):
    org, args, lib = scope
    workflow = org.knowledge_dir / "workflows" / "import.md"
    workflow.write_text(workflow.read_text().replace(
        "steps:", "rework_roles: [role-review]\nrework_target: role-load\nsteps:"))
    doc = document()
    doc["steps"].append({**doc["steps"][0], "step_id": "review", "title": "Review"})
    publish(lib, doc)
    publish(lib, document("other"))
    start = hook.admit_session("job", "import", **args)["guides"]["assignment"]
    save = {"action": "checkpoint", "guide_id": "import", "status": "completed"}
    request_guide(org, "job", start, {**save, "request_id": "load", "expected_version": 0})
    review = hook.handoff_session("job", "review", **args)["guides"]["assignment"]
    done = request_guide(org, "job", review, {**save, "request_id": "check", "expected_version": 1})
    other = request_guide(org, "job", review, {**save, "guide_id": "other", "request_id": "ok",
                                               "expected_version": 0})
    back = hook.rework_session("job", "wrong mapping", **args)["guides"]
    assert back["items"][0]["step_id"] == "check"
    resume = {"action": "resume", "guide_id": "import"}
    retry = request_guide(org, "job", back["assignment"], resume)
    assert retry["checkpoint"]["status"] == "retry"
    assert retry["checkpoint"]["step_id"] == "check"
    assert retry["history"] == done["checkpoint"]
    unaffected = request_guide(org, "job", back["assignment"], {**resume, "guide_id": "other"})
    assert unaffected["checkpoint"] == other["checkpoint"]


def test_resume_handoff_and_revocation(scope, monkeypatch):
    org, args, lib = scope
    publish(lib, document())
    first = hook.admit_session("job", "import", **args)["guides"]["assignment"]
    request = {"action": "checkpoint", "status": "blocked", "step_id": "check", "guide_id": "import",
               "request_id": "save", "expected_version": 0}
    reply = request_guide(org, "job", first, request)
    assert reply["checkpoint"]["version"] == 1
    assert request_guide(org, "job", first, request) == reply
    with pytest.raises(ValueError):
        request_guide(org, "job", first, {**request, "request_id": "stale"})
    handoff = hook.handoff_session("job", "Please review", **args)
    current = handoff["guides"]["assignment"]
    assert first != current and handoff["role_id"] == "role-review"
    assert handoff["guide_context"]["reason"] == "checkpoint"
    assert handoff["guide_context"]["step"]["action"] == "Count IDs"
    resume = {"action": "resume", "guide_id": "import"}
    with pytest.raises(ValueError):
        request_guide(org, "job", first, resume)
    assert request_guide(org, "job", current, resume)["checkpoint"]["status"] == "blocked"
    with pytest.raises(ValueError):
        request_guide(org, "job", current, {**resume, "team_id": "other"})
    monkeypatch.setattr(team_directories, "match_team", lambda *a: replace(args["team"].route, team_id="other"))
    with pytest.raises(ValueError):
        request_guide(org, "job", current, resume)
