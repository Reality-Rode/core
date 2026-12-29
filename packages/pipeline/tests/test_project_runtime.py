from dataclasses import replace
import os
import re
import subprocess

import pytest

from pipeline import project_runtime, workflow_access
from pipeline.org_resolver import OrgPaths, find_code_root


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    profile = root / ".reality-rode"
    checkout = root / "project with spaces"
    checkout.mkdir()
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    org = OrgPaths(
        org_id="synthetic", code_root=find_code_root(), org_root=root,
        target_repo_root=checkout, knowledge_dir=root, evals_dir=root, data_dir=root,
        traces_dir=root, research_dir=root, manifest=None,
    )
    return org, profile


def test_dedicated_python_is_read_only_to_preview_and_ignores_project_imports(project, monkeypatch):
    org, profile = project
    key = project_runtime.runtime_key(org)
    assert re.fullmatch(r"[0-9a-f]{64}", key)
    assert project_runtime.runtime_key(replace(org, org_id="second")) != key
    assert project_runtime.runtime_key(replace(org, target_repo_root=profile)) != key
    assert project_runtime.runtime_key(replace(org, code_root=profile)) != key
    assert project_runtime.runtime_python(org) is None
    assert not profile.exists()

    # A local project and a poisoned PYTHONPATH must not affect Studio imports.
    (org.target_repo_root / "pipeline.py").write_text("raise RuntimeError()", encoding="utf-8")
    (org.target_repo_root / "yaml.py").write_text("raise RuntimeError()", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(org.target_repo_root))
    python = project_runtime.ensure_runtime(org)
    expected = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    assert python == profile / "project-runtimes" / key / expected
    assert not (profile / "workflow-access.json").exists()
    result = subprocess.run(
        [str(python), "-I", "-B", "-m", "pipeline.session_hook", "--help"],
        cwd=org.target_repo_root, capture_output=True, text=True, timeout=12, check=True,
    )
    assert "admit" in result.stdout
    assert not list(org.target_repo_root.glob("__pycache__"))

    def fail_if_executed(*args, **kwargs):
        pytest.fail("Looking up an existing runtime executed a subprocess")

    monkeypatch.setattr(project_runtime.subprocess, "run", fail_if_executed)
    assert project_runtime.runtime_python(org) == python
    assert project_runtime.ensure_runtime(org) == python
    extra = project_runtime._runtime_site(python.parent.parent) / "user.pth"
    extra.touch(mode=0o600)
    assert project_runtime.runtime_python(org) is None
    with pytest.raises(ValueError, match="^REFUSE_RUNTIME_CONFLICT$"):
        project_runtime.ensure_runtime(org)
    extra.unlink()
    python.write_bytes(b"altered")
    assert project_runtime.runtime_python(org) is None
    with pytest.raises(ValueError, match="^REFUSE_RUNTIME_CONFLICT$"):
        project_runtime.ensure_runtime(org)
    assert python.read_bytes() == b"altered"


def test_python_upgrade_provisions_a_sibling_without_mutating_previous_runtime(project, monkeypatch):
    org, _ = project
    key = project_runtime.runtime_key(org)
    python = project_runtime.ensure_runtime(org)
    before = python.read_bytes()
    # Simulate a change in the host's version identity only.
    identity = project_runtime._host_identity()
    identity[0][2] += 1
    with monkeypatch.context() as updated:
        updated.setattr(project_runtime, "_host_identity", lambda: identity)
        assert project_runtime.runtime_key(org) != key
        assert project_runtime.runtime_python(org) is None
        replacement = project_runtime.ensure_runtime(org)
        assert replacement != python and replacement.is_file()
    assert python.read_bytes() == before
    assert project_runtime.runtime_python(org) == python


def test_probe_failure_leaves_no_published_runtime_and_allows_retry(project, monkeypatch):
    org, profile = project

    def unavailable(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    with monkeypatch.context() as broken:
        broken.setattr(project_runtime.subprocess, "run", unavailable)
        with pytest.raises(ValueError, match="REFUSE_RUNTIME"):
            project_runtime.ensure_runtime(org)
    assert project_runtime.runtime_python(org) is None
    assert not list((profile / "project-runtimes").glob(".stage-*"))
    assert project_runtime.ensure_runtime(org) == project_runtime.runtime_python(org)


def test_refuses_profile_below_project(project, monkeypatch):
    org, _ = project
    profile = org.target_repo_root / ".reality-rode"
    monkeypatch.setattr(workflow_access, "_profile_directory", lambda: profile)
    with pytest.raises(ValueError, match="REFUSE_RUNTIME"):
        project_runtime.ensure_runtime(org)
    assert project_runtime.runtime_python(org) is None
    assert not profile.exists()


def test_refuses_to_load_sources_from_project_checkout(project):
    org, profile = project
    outside = replace(org, code_root=org.target_repo_root)
    with pytest.raises(ValueError, match="REFUSE_RUNTIME"):
        project_runtime.ensure_runtime(outside)
    assert not profile.exists()
