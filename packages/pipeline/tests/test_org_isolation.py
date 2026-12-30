"""Organization paths must stay separate even when one root contains the others."""

import os

import pytest

from pipeline.org_context import resolve_org


def _link_directory(link, target):
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("directory", ["knowledge", "data", "traces", "evals", "research"])
def test_default_directory_cannot_alias_named_organization(tmp_path, directory):
    studio = tmp_path / "orgs" / "studio"
    private = studio / directory
    private.mkdir(parents=True)
    (studio / "org.yaml").write_text("id: studio\nname: Studio\n", encoding="utf-8")
    _link_directory(tmp_path / directory, private)
    assert getattr(resolve_org(tmp_path, "studio"), directory + "_dir") == private
    with pytest.raises(ValueError, match="organization boundary"):
        resolve_org(tmp_path)


def test_named_namespace_cannot_be_redirected_into_default_knowledge(tmp_path):
    knowledge = tmp_path / "knowledge"
    studio = knowledge / "studio"
    studio.mkdir(parents=True)
    (studio / "org.yaml").write_text("id: studio\nname: Studio\n", encoding="utf-8")
    _link_directory(tmp_path / "orgs", knowledge)
    with pytest.raises(ValueError, match="organization boundary"):
        resolve_org(tmp_path, "studio")
