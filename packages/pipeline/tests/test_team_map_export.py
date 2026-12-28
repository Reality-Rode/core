import json
from pathlib import Path
import shutil

import yaml

from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org


def test_examples_are_separate_from_the_current_team_and_absent_from_scoped_exports(tmp_path):
    repo = tmp_path / "checkout"
    root = Path(__file__).resolve().parents[3]
    shutil.copytree(root / "templates", repo / "templates")
    shutil.copytree(repo / "templates/base-software-dev/knowledge", repo / "knowledge")
    other = repo / "orgs" / "other"
    shutil.copytree(repo / "templates/game-dev-studio/knowledge", other / "knowledge")
    studio = yaml.safe_load((repo / "templates/game-dev-studio/template.yaml").read_text(encoding="utf-8"))
    manifest = {"id": "other", "name": "Other", "active_roles": studio["active_roles"]}
    (other / "org.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    for name, org, kwargs in [
        ("default", resolve_org(repo), {}),
        ("other", resolve_org(repo, "other"), {}),
        ("override", resolve_org(repo), {"knowledge_dir": other / "knowledge"}),
    ]:
        dest = tmp_path / name
        export_ui(dest, org=org, **kwargs)
        payload = json.loads((dest / "workflow.json").read_text(encoding="utf-8"))
        maps = payload["team_maps"]
        if name == "default":
            assert set(maps) == {"current", "base-software-dev", "game-dev-studio"}
            assert maps["current"] == maps["base-software-dev"]
            assert "role-producer" not in json.dumps(maps["current"])
            assert maps["game-dev-studio"]["workflows"][0]["id"] == "game-delivery"
        else:
            assert set(maps) == {"current"}
            assert maps["current"]["workflows"][0]["id"] == "game-delivery"
            assert "role-planner" not in json.dumps(maps)
