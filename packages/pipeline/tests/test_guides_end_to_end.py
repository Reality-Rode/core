"""Deterministic catalog pilot through the same Guide endpoints as agents."""
import csv
from types import SimpleNamespace

import pytest

from knowledge.guides import json_size, json_text
from pipeline import session_hook, team_directories, workflow_guides
from pipeline.export_ui import export_ui
from pipeline.guide_library import GuideLibrary
from pipeline.guide_session import request_guide
from pipeline.org_context import resolve_org
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_guard import build_assignment_pack


GUIDE = "catalog-import"
FIX = "duplicate-example"
SESSION = "catalog-pilot"
RUN = "catalog-run"
WORKFLOW = "catalog"
ROLES = ("role-importer", "role-reviewer")
BODY_MARKER = "pilotbodymarkerd274"
QUERY = "supplier remapping"
CORRECTION = "Use supplier_id for the catalog ID."
FIX_BODY = f"{BODY_MARKER}\nSupplier remapping example\n{CORRECTION}\n"
FILLER = "Unrelated matière 🚚 stock handling instructions.\n\n"


def _document(team, scope, *, large=False):
    def step(step_id, title, action, check, failure, references=()):
        return dict(step_id=step_id, title=title, action=action, success_check=check,
                    failure_guidance=failure, section_ids=list(references))

    example = f"{FIX_BODY}{scope}\n"
    chapters = []
    if large:
        remaining = 2**20 - len(example.encode())
        lines, padding = divmod(remaining, len(FILLER.encode()))
        chapters.append(dict(section_id="stock", title="Stock handling", body=FILLER * lines + "x" * padding))
    return dict(
        guide_id=GUIDE, team_id=team, owner="Catalog team", title=f"{scope} catalog instructions",
        description="Use when importing a supplier CSV.", links=[{"role_id": ROLES[0]}],
        steps=[
            step("import", "Import the CSV", "Stage the supplier rows.",
                 "Row count matches the supplier file.", "Keep the draft unpublished."),
            step("validate", "Validate product IDs", "Count distinct nonblank product IDs.",
                 "Row count and unique ID count match.", "Use the duplicate examples.", [FIX]),
            step("reconcile", "Reconcile totals", "Compare source and draft totals.",
                 "Totals match.", "Check the staged amounts."),
            step("review", "Review the draft", "Independently count IDs and reconcile totals.",
                 "Every ID is unique and totals match.", "Return to the importer."),
        ],
        sections=[*chapters, dict(section_id=FIX, title=f"{scope} duplicate examples", body=example)],
    )


def _publish(library, document, version=0):
    saved = library.save(document, version)
    return library.publish(document["guide_id"], saved["version"])["published_revision"]


def _knowledge(org):
    workflows = org.knowledge_dir / "workflows"
    workflows.mkdir(parents=True)
    (workflows / f"{WORKFLOW}.md").write_text(
        f"---\nid: {WORKFLOW}\ntype: workflow\nsteps: [{', '.join(ROLES)}]\n---\n",
        encoding="utf-8",
    )
    for role in ROLES:
        (org.knowledge_dir / f"{role}.md").write_text(
            f"---\nid: {role}\ntype: role\nrequired_ids: [catalog-uniqueness]\n---\n"
            "Follow the catalog checks.\n", encoding="utf-8",
        )
    (org.knowledge_dir / "catalog-uniqueness.md").write_text(
        "---\nid: catalog-uniqueness\ntype: policy\n---\n"
        "Keep catalogs with duplicate IDs unpublished.\n", encoding="utf-8",
    )


def _managed_pack(org, team):
    assignment = {
        "assignment_id": "catalog-assignment", "team_id": team, "role_id": ROLES[0],
        "step_id": "import", "rejected_submissions": [], "allowed_actions": ["read"],
        "exclusive_paths": ["fixtures/"], "provider": {"transport_kind": "app_server_stdio"},
    }
    run = {"run_id": RUN, "workflow_id": WORKFLOW, "team_id": team,
           "spec": {"steps": [{"step_id": "import"}]}}
    return build_assignment_pack(
        org.knowledge_dir, assignment=assignment, role_id=ROLES[0], task="Import the supplier CSV",
        max_pack_bytes=32_000,
        guide_hints=lambda pack: workflow_guides.hints(
            org.data_dir, run, assignment, pack, lambda workflow, candidate: team,
        ),
    )


def _supplier(path):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["supplier_id", "legacy_id", "cents"])
        writer.writeheader()
        for number in range(1, 1001):
            writer.writerow(dict(supplier_id=number, legacy_id=min(number, 999), cents=number))


def _counts(rows, id_field):
    return (len({row[id_field] for row in rows if row[id_field]}),
            sum(int(row["cents"]) for row in rows))


def _rows(path):
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def _save_draft(path, rows, id_field):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["supplier_id", "legacy_id", "cents", "product_id"])
        writer.writeheader()
        writer.writerows({**row, "product_id": row[id_field]} for row in rows)


def _apply_correction(draft, example):
    instruction, = (line for line in example.splitlines() if line.startswith("Use "))
    _save_draft(draft, _rows(draft), instruction.split()[1])


def _export_contains_no_reference(org, destination):
    export_ui(destination, org=org, data_dir=org.data_dir, knowledge_dir=org.knowledge_dir, skip_usage=True)
    paths = sorted(path for path in destination.rglob("*") if path.is_file())
    assert (destination / "knowledge.json") in paths
    assert (destination / "traces.json") in paths
    assert all(BODY_MARKER.encode() not in path.read_bytes() for path in paths)
    assert all(QUERY.encode() not in path.read_bytes() for path in paths)


def _pilot(root, supplier, monkeypatch, *, large):
    root.mkdir()
    org = resolve_org(root)
    _knowledge(org)
    team = "catalog"
    document = _document(team, "supplier", large=large)
    library = GuideLibrary(org.data_dir, team)
    revision = _publish(library, document)
    route = team_directories.TeamRoute("default", team, (WORKFLOW,), ROLES, ("catalog-uniqueness",), root)
    unrelated = team_directories.TeamRoute("default", "unrelated", (WORKFLOW,), ROLES, (), root)
    directory = root / "work"
    directory.mkdir()
    monkeypatch.chdir(directory)
    monkeypatch.setattr(session_hook, "time", SimpleNamespace(time=lambda: 1_800_000_000.25))
    monkeypatch.setattr(team_directories, "match_team", lambda code_root, cwd: route if cwd == directory else unrelated)
    monkeypatch.setattr(WorkflowAccess, "shared_policies", lambda self: {})
    args = dict(knowledge_dir=org.knowledge_dir, data_dir=org.data_dir, repo=root,
                team=session_hook._TeamAdmission(route, (), frozenset()), workflow_id=WORKFLOW)
    startup = session_hook.admit_session(SESSION, "Import the supplier CSV", workflow_run_id=RUN, **args)
    assert startup["ok"], startup
    assert startup["guides"]["items"][0]["revision"] == revision
    assert json_size(startup["guides"]) <= 1024
    managed = _managed_pack(org, team)
    assert managed["guides"]["items"][0]["guide_id"] == GUIDE
    assert "catalog-uniqueness" in managed["required_ids"]
    assert GUIDE not in managed["required_ids"]
    for pack in startup, managed:
        assert BODY_MARKER not in json_text(pack)
        assert QUERY not in json_text(pack)
    assignment = startup["guides"]["assignment"]
    responses = []

    def call(action, **fields):
        response = request_guide(org, SESSION, assignment, {"action": action, **fields})
        assert json_size(response) <= 8192
        responses.append(response)
        return response

    def read(step):
        reply = call("read", guide_id=GUIDE)["step"]
        assert reply["step_id"] == step
        return reply

    def save(step, current_version, *, status="completed"):
        return call("checkpoint", guide_id=GUIDE, step_id=step, status=status,
                    expected_version=current_version, request_id=f"update-{current_version}")["checkpoint"]

    read("import")
    draft = root / "staged-catalog.csv"
    _save_draft(draft, _rows(supplier), "legacy_id")
    staged = draft.read_bytes()
    save("import", 0)
    read("validate")
    assert _counts(_rows(draft), "product_id") == (999, 500_500)
    blocked = save("validate", 1, status="blocked")
    assert (blocked["step_id"], blocked["last_completed_step_id"], blocked["status"]) == (
        "validate", "import", "blocked",
    )

    # Retain persistence across a new admission and prove a newly published revision
    # cannot move the staged item's pinned checkpoint.
    updated = {**document, "title": "New catalog revision"}
    restarted_library = GuideLibrary(org.data_dir, team)
    assert _publish(restarted_library, updated, restarted_library.get(GUIDE)["version"]) > revision
    restarted = session_hook.admit_session(SESSION, "Resume the supplier CSV", **args)
    assert restarted["guides"]["items"][0]["step_id"] == "validate"
    assignment = restarted["guides"]["assignment"]
    resumed = call("resume", guide_id=GUIDE)["checkpoint"]
    assert resumed == blocked
    assert draft.read_bytes() == staged
    read("validate")
    search = call("search", guide_id=GUIDE, query=QUERY)
    assert len(search["items"]) == 1
    hit = search["items"][0]
    assert hit["section_id"] == FIX and hit["revision"] == revision
    fix = call("read", guide_id=GUIDE, section_id=FIX, cursor=hit["cursor"])
    assert CORRECTION in fix["section"]["body"]
    _apply_correction(draft, fix["section"]["body"])
    assert _counts(_rows(draft), "product_id")[0] == 1000
    save("validate", 2)
    read("reconcile")
    assert _counts(_rows(draft), "product_id")[1] == 500_500
    save("reconcile", 3)
    handoff_args = {key: value for key, value in args.items() if key != "workflow_id"}
    previous_assignment = assignment
    handoff = session_hook.handoff_session(SESSION, "Reconcile the corrected draft", **handoff_args)
    assert handoff["ok"] and handoff["role_id"] == ROLES[1], handoff
    assignment = handoff["guides"]["assignment"]
    with pytest.raises(ValueError, match="Re-admit"):
        request_guide(org, SESSION, previous_assignment, {"action": "resume", "guide_id": GUIDE})
    read("review")
    answer = _counts(_rows(draft), "product_id")
    assert answer == (1000, 500_500)
    assert save("review", 4)["status"] == "completed"

    monkeypatch.chdir(root)
    with pytest.raises(ValueError):
        request_guide(org, SESSION, assignment, {"action": "search", "query": QUERY})
    assert GuideLibrary(org.data_dir, "unrelated").request(
        {"run_id": RUN, "work_id": f"session:{SESSION}"}, {"action": "search", "query": QUERY},
    ) == {"items": [], "next_cursor": None}
    recorded = session_hook.record_session(SESSION, ["read_file"], knowledge_dir=org.knowledge_dir,
                                           data_dir=org.data_dir, repo=root, outcome="passed")
    assert recorded.get("passed"), recorded
    log_paths = [*org.data_dir.rglob("*.json"), *org.data_dir.rglob("*.jsonl")]
    assert any(path.name == f"{SESSION}.json" for path in log_paths)
    assert any(path.suffix == ".jsonl" for path in log_paths)
    for path in log_paths:
        log = path.read_bytes()
        assert BODY_MARKER.encode() not in log
        assert QUERY.encode() not in log
    _export_contains_no_reference(org, root / "export")

    chapter_reads = [response["section"]["section_id"] for response in responses if "section" in response]
    assert chapter_reads == [FIX]
    return dict(
        answer=answer, startup_bytes=(len(startup["pack_text"].encode()) + json_size(startup["guides"])
                                      + json_size(startup["guide_context"])),
        managed_pack_bytes=json_size(managed),
        guide_reply_bytes=sum(map(json_size, responses)), guide_turns=len(responses),
        repeated_imports=0, repeated_step_reads=1, reference_reads=chapter_reads,
        manual_bytes=sum(len(section["body"].encode()) for section in document["sections"]),
    )


def test_catalog_pilot_recovers_on_pinned_revision_without_increasing_startup_bytes(tmp_path, monkeypatch):
    supplier = tmp_path / "supplier.csv"
    _supplier(supplier)
    # A short, inline manual supplies the same correction without Guide protocol turns.
    document = _document("catalog", "supplier")
    inline_manual = json_text({"steps": document["steps"], "sections": document["sections"]})
    inline_draft = tmp_path / "inline-draft.csv"
    _save_draft(inline_draft, _rows(supplier), "legacy_id")
    assert _counts(_rows(inline_draft), "product_id") == (999, 500_500)
    _apply_correction(inline_draft, document["sections"][0]["body"])
    inline = dict(answer=_counts(_rows(inline_draft), "product_id"),
                  manual_bytes=len(inline_manual.encode()), guide_turns=0,
                  repeated_imports=0, repeated_step_reads=1)
    short = _pilot(tmp_path / "short", supplier, monkeypatch, large=False)
    large = _pilot(tmp_path / "large", supplier, monkeypatch, large=True)
    assert large["manual_bytes"] == 2**20
    assert inline["answer"] == large["answer"] == (1000, 500_500)
    assert {**short, "manual_bytes": large["manual_bytes"]} == large
    print(json_text({"inline_reference": inline, "short_guide": short, "large_guide": large}))


def test_identical_ids_isolate_titles_snippets_cursors_and_checkpoints(tmp_path):
    custom_root = tmp_path / "orgs" / "other-org"
    custom_root.mkdir(parents=True)
    (custom_root / "org.yaml").write_text("id: other-org\nname: Other organization\n", encoding="utf-8")
    context = {"run_id": RUN, "work_id": SESSION, "actor": ROLES[0]}
    scopes = {}
    for org_id in ("default", "other-org"):
        org = resolve_org(tmp_path, org_id)
        for team in ("north", "south"):
            marker = f"{org_id}-{team}"
            library = GuideLibrary(org.data_dir, team)
            revision = _publish(library, _document(team, marker))
            scopes[marker] = (org, team, revision)

    def request(library, action, **fields):
        return library.request(context, {"action": action, **fields})

    replies = {}
    for marker, (org, team, revision) in scopes.items():
        library = GuideLibrary(org.data_dir, team)
        assert [item["title"] for item in request(library, "list")["items"]] == [
            f"{marker} catalog instructions",
        ]
        hit, = request(library, "search", query=QUERY)["items"]
        assert hit["title"] == f"{marker} catalog instructions"
        assert marker in hit["excerpt"]
        assert (hit["guide_id"], hit["revision"], hit["section_id"]) == (GUIDE, revision, FIX)
        with pytest.raises(ValueError, match="No checkpoint"):
            request(library, "resume", guide_id=GUIDE)
        reference = request(library, "read", guide_id=GUIDE, section_id=FIX, cursor=hit["cursor"])
        assert marker in reference["section"]["body"]
        checkpoint = request(
            library, "checkpoint", guide_id=GUIDE, step_id="import", expected_version=0,
            status="blocked", request_id="same-update",
        )
        replies[marker] = (hit, checkpoint)
        for foreign in scopes.keys() - {marker}:
            assert foreign not in json_text(reference)
            assert foreign not in json_text(hit)

    for marker, (org, team, _) in scopes.items():
        restarted = GuideLibrary(org.data_dir, team)
        assert request(restarted, "resume", guide_id=GUIDE) == replies[marker][1]
        for foreign in replies.keys() - {marker}:
            cursor = replies[foreign][0]["cursor"]
            with pytest.raises(ValueError, match="cursor is invalid"):
                request(restarted, "read", guide_id=GUIDE, section_id=FIX, cursor=cursor)
