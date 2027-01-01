"""Files that the project's tools write do not fail a session, if the organization's owner listed them."""
import contextlib
import json
import os

import pytest
import yaml

from knowledge.org_schema import OrgManifest
from test_studio_handoff import studio  # noqa: F401
from test_studio_worktrees import ENGINEER, REVIEWER, git, record, state, trees, write  # noqa: F401

LISTED = "ProjectSettings/PackageManagerSettings.asset"
OTHER = "ProjectSettings/TagManager.asset"


@pytest.fixture
def listed(trees):  # noqa: F811
    cli, project, org, _ = trees
    for path in (LISTED, OTHER):
        write(project, path, "old")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "Settings")
    allow(org, LISTED)
    return cli, project, org


def allow(org, *paths):
    path = org / "org.yaml"
    path.write_text(yaml.safe_dump(yaml.safe_load(path.read_text(encoding="utf-8")) | {"tool_written_files": list(paths)}),
                    encoding="utf-8")


@pytest.mark.parametrize("role, actions, own", ((ENGINEER, "edit_file src/a.py", "src/a.py"), (REVIEWER, "read_file a", None)))
def test_a_listed_file_is_shown_and_does_not_fail(listed, role, actions, own):
    cli, project, _ = listed
    cli("admit", *role, session="s")
    write(project, LISTED, "new")
    if own:
        write(project, own)
    result = record(cli, "s", actions)
    assert result["passed"] and result["git_check"]["external"] == {"tool_written": [LISTED]}
    assert LISTED in result["git_check"]["changed"] and f"do not fail a session: {LISTED}" in result["reason"]


def test_a_new_listed_file_and_a_committed_one(listed):
    cli, project, org = listed
    allow(org, LISTED, "ProjectSettings/New.asset")
    cli("admit", *ENGINEER, session="s")
    write(project, "ProjectSettings/New.asset")
    write(project, LISTED, "new")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "Tool files")
    assert record(cli, "s", "read_file a")["passed"]


@pytest.mark.parametrize("role", (ENGINEER, REVIEWER))
def test_any_other_change_still_fails(listed, role):
    cli, project, _ = listed
    cli("admit", *role, session="s")
    write(project, LISTED, "new")
    write(project, OTHER, "new")
    result = record(cli, "s", "read_file a")
    assert not result["passed"] and result["git_check"]["ambiguous"] == [OTHER]


@pytest.mark.parametrize("role", (ENGINEER, REVIEWER))
@pytest.mark.parametrize("report", (LISTED, LISTED.lower(), "ProjectSettings/", "{project}/" + LISTED, "ProjectSettings/*.asset"))
def test_a_session_that_reports_the_change_is_still_responsible(listed, role, report):
    cli, project, _ = listed
    cli("admit", *role, session="s")
    write(project, LISTED, "new")
    result = record(cli, "s", "edit_file " + report.format(project=project.as_posix()))
    assert not result["passed"] and "tool_written" not in result["git_check"].get("external", {})
    # Leaving it out of the next report does not take it back.
    assert not record(cli, "s", "read_file a")["passed"]


@pytest.mark.parametrize("change", ("delete", "link"))
def test_a_deleted_or_replaced_file_still_fails(listed, change):
    cli, project, _ = listed
    cli("admit", *ENGINEER, session="s")
    (project / LISTED).unlink()
    if change == "link":
        try:
            os.symlink(project / OTHER, project / LISTED)
        except OSError:
            pytest.skip("Links need a permission here")
    assert not record(cli, "s", "read_file a")["passed"]


@pytest.mark.parametrize("role", (ENGINEER, REVIEWER))
@pytest.mark.parametrize("report", ("edit_file", "apply_patch", "edit_file PackageManagerSettings.asset", "edit_file unity settings",
                                    "edit_file game/" + LISTED, "edit_file *.asset", "edit_file " + LISTED + ".",
                                    "edit_file " + LISTED + "::$DATA", "edit_file ProjectSettings./PackageManagerSettings.asset. .",
                                    "edit_file ProjectSettings/PACKAG~1.ASS", "edit_file /mnt/other/" + LISTED,
                                    "edit_file /mnt/other/ProjectSettings/",
                                    f"edit_file /mnt/other/{LISTED}, src/a.py", f"edit_file src/a.py /mnt/other/{LISTED}",
                                    f"edit_file src/a.py;/mnt/other/{LISTED}", 'edit_file path="/mnt/other/ProjectSettings"'))
def test_an_unclear_report_keeps_the_session_responsible(listed, role, report):
    cli, project, _ = listed
    cli("admit", *role, session="s")
    write(project, LISTED, "new")
    for actions in (report, "read_file a"):
        assert not record(cli, "s", actions)["passed"]


@pytest.mark.parametrize("extra", (("--telemetry-json", "not json"), ("--assigned-paths", "docs/")))
def test_a_refused_record_still_counts_as_a_report(listed, extra):
    cli, project, _ = listed
    cli("admit", *ENGINEER, session="s")
    write(project, LISTED, "new")
    with contextlib.suppress(ValueError):
        cli("record", "--actions", f"edit_file {LISTED}", "--outcome", "passed", *extra, session="s", ok=False)
    assert not record(cli, "s", "read_file a")["passed"]


@pytest.mark.parametrize("field", ("reset_required", "acknowledged"))
def test_a_record_refused_for_a_reset_still_counts_as_a_report(listed, field):
    cli, project, org = listed
    cli("admit", *ENGINEER, session="s")
    write(project, LISTED, "new")
    path, = org.rglob("s.json")
    saved = json.loads(path.read_text(encoding="utf-8"))
    stopped = {"reset_required": True} if field == "reset_required" else {"intervention": {"acknowledged": True}}
    path.write_text(json.dumps(saved | {"watchdog": stopped}), encoding="utf-8")
    cli("record", "--actions", f"edit_file {LISTED}", "--outcome", "passed", session="s", ok=False)
    after = json.loads(path.read_text(encoding="utf-8"))
    assert after["git_declared_writes"] == [LISTED]
    path.write_text(json.dumps(after | {"watchdog": {}}), encoding="utf-8")
    assert not record(cli, "s", "read_file a")["passed"]


def test_a_report_before_the_change_counts_too(listed):
    cli, project, _ = listed
    cli("admit", *ENGINEER, session="s")
    record(cli, "s", "edit_file")
    write(project, LISTED, "new")
    assert not record(cli, "s", "read_file a")["passed"]


def test_a_clear_report_about_something_else_does_not_matter(listed, tmp_path):
    cli, project, _ = listed
    cli("admit", *ENGINEER, session="s")
    write(project, "src/a.py")
    write(project, LISTED, "new")
    for path in ("src/a.py", "src/removed.py", "src", str(tmp_path / "notes.txt"), "src/a.py, src/b.py:12", 'path="src/a.py"'):
        assert record(cli, "s", f"edit_file {path}")["passed"], path


def remove_in_git(project):
    git(project, "rm", "-q", "--cached", LISTED)


def link_in_git(project):
    blob = git(project, "rev-parse", f"HEAD:{OTHER}").strip()
    git(project, "update-index", "--cacheinfo", f"120000,{blob},{LISTED}")


def executable_in_git(project):
    git(project, "update-index", "--chmod=+x", LISTED)


@pytest.mark.parametrize("role", (ENGINEER, REVIEWER))
@pytest.mark.parametrize("commit", (False, True))
@pytest.mark.parametrize("change", (remove_in_git, link_in_git, executable_in_git))
def test_a_normal_file_on_disk_does_not_hide_a_change_in_git(listed, role, commit, change):
    cli, project, _ = listed
    cli("admit", *role, session="s")
    change(project)
    if commit:
        git(project, "commit", "-qm", "Change")
    write(project, LISTED, "new")
    result = record(cli, "s", "read_file a")
    assert not result["passed"] and "tool_written" not in result["git_check"].get("external", {})


@pytest.mark.skipif(os.name == "nt", reason="Windows has no executable mode")
def test_making_the_file_executable_still_fails(listed):
    cli, project, _ = listed
    cli("admit", *ENGINEER, session="s")
    (project / LISTED).chmod(0o755)
    assert not record(cli, "s", "read_file a")["passed"]


def test_only_files_listed_before_the_session_count(listed):
    cli, project, org = listed
    allow(org)
    cli("admit", *ENGINEER, session="early")
    allow(org, LISTED)
    cli("admit", *ENGINEER, session="later")
    write(project, LISTED, "new")
    cli("admit", *ENGINEER, session="early")
    assert not record(cli, "early", "read_file a")["passed"]
    assert record(cli, "later", "read_file a")["passed"]
    allow(org)
    assert not record(cli, "later", "read_file a")["passed"]


def test_it_covers_handoffs(listed):
    cli, project, _ = listed
    cli("admit", "--task", "Dash brief")
    write(project, LISTED, "new")
    assert record(cli, "build", "read_file a")["passed"]
    # The next role must receive exactly what was recorded, so a later change needs a new record.
    write(project, LISTED, "newer")
    assert "Record the current candidate again" in cli("handoff", "--text", "Checked", ok=False)["error"]
    assert record(cli, "build", "read_file a")["passed"]
    assert cli("handoff", "--text", "Checked")["ok"]
    write(project, LISTED, "newest")
    assert record(cli, "build", "read_file a")["passed"]


@pytest.mark.parametrize("path", (
    "", "/etc/a", "../a", "a/../b", "a//b", "a/", "./a", "*.asset", "a[1]", "C:/a", "a\\b", ".git/config", "a ", "con", "a\nb",
    "progra~1/a",
))
def test_only_exact_files_can_be_listed(path):
    with pytest.raises(ValueError):
        OrgManifest(id="a", name="A", tool_written_files=[path])


def test_the_list_is_short_and_has_no_repeats():
    assert OrgManifest(id="a", name="A", tool_written_files=[LISTED, "My folder/b.txt"]).tool_written_files[0] == LISTED
    for paths in (["a", "A"], [f"f{number}" for number in range(51)]):
        with pytest.raises(ValueError):
            OrgManifest(id="a", name="A", tool_written_files=paths)
