import pytest
import yaml
import os
import subprocess
import sys
from pathlib import Path

from pipeline.org_resolver import confined_path, find_code_root, select_org
from pipeline.org_context import resolve_org
from knowledge.org_schema import OrgManifest, validate_slug


def test_default_and_named_org(tmp_path):
    (tmp_path / "pyproject.toml").touch()
    package = tmp_path / "packages/pipeline/src/pipeline"
    package.mkdir(parents=True)
    assert find_code_root(package) == tmp_path
    default = resolve_org(tmp_path)
    assert default.org_root == tmp_path and default.manifest is None
    root = tmp_path / "orgs/game-dev"
    root.mkdir(parents=True)
    (root / "org.yaml").write_text(yaml.safe_dump({"id": "game-dev", "name": "Game", "target_repo": {"path": str(tmp_path / "project")}}))
    org = resolve_org(tmp_path, "game-dev")
    assert org.org_root == root and org.knowledge_dir == root / "knowledge"
    assert org.target_repo_root == tmp_path / "project"
    assert org.manifest.id == "game-dev"
    with pytest.raises(ValueError):
        resolve_org(tmp_path, "unknown")


@pytest.mark.parametrize("value", ["../evil", "CON", "con", "lpt1", "a_b", "", "a/b", "é"])
def test_invalid_slugs(value):
    with pytest.raises(ValueError):
        validate_slug(value)


def test_confinement_and_manifest_id(tmp_path):
    org = tmp_path / "orgs/game"
    org.mkdir(parents=True)
    (org / "org.yaml").write_text("id: other\nname: Other\n")
    with pytest.raises(ValueError, match="does not match"):
        resolve_org(tmp_path, "game")
    for path in ("../outside", "C:\\elsewhere", "/outside"):
        with pytest.raises(ValueError):
            confined_path(org, path)
    with pytest.raises(ValueError):
        OrgManifest.model_validate({"id":"game", "name":"Game", "evals":{"cases":"../outside"}})


def test_selector_precedence(tmp_path):
    pointer = tmp_path / "active"
    pointer.write_text("pointed")
    assert select_org("chosen", environ={"RR_ORG":"environment"}, pointer=pointer) == "chosen"
    assert select_org(environ={"RR_ORG":"environment"}, pointer=pointer) == "environment"
    assert select_org(environ={}, pointer=pointer) == "pointed"
    assert select_org(environ={}) == "default"


def test_stdlib_only_default_resolution(tmp_path):
    pipeline_src = Path(__file__).resolve().parents[1] / "src"
    env = {**os.environ, "PYTHONPATH": str(pipeline_src)}
    script = "from pipeline.org_resolver import resolve_org; import sys; assert resolve_org(sys.argv[1]).org_id == 'default'"
    result = subprocess.run([sys.executable, "-S", "-c", script, str(tmp_path)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_named_resolution_requires_validating_loader(tmp_path):
    from pipeline.org_resolver import resolve_org as pure_resolve
    root = tmp_path / "orgs/game"
    root.mkdir(parents=True)
    (root / "org.yaml").write_text("id: game\nname: Game\n")
    with pytest.raises(ValueError, match="manifest loader"):
        pure_resolve(tmp_path, "game")
    from knowledge.org_schema import load_manifest
    assert pure_resolve(tmp_path, "game", manifest_loader=load_manifest).manifest.id == "game"


def test_linked_org_root_cannot_overlap_another_org(tmp_path):
    nested = tmp_path / "orgs" / "beta" / "nested"
    nested.mkdir(parents=True)
    (nested / "org.yaml").write_text("id: alpha\nname: Alpha\n")
    try:
        (tmp_path / "orgs" / "alpha").symlink_to(nested, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="symbolic link or junction"):
        resolve_org(tmp_path, "alpha")
