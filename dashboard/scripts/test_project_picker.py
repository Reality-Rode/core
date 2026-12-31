"""Exercise the same isolated helper the authenticated server invokes."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


def request(payload, root=Path(__file__).parents[2]):
    response = subprocess.run(
        [sys.executable, "-I", "-B", str(root / "dashboard/server/pickFolder.py")],
        input=json.dumps(payload), capture_output=True, text=True, check=True, timeout=15,
    )
    return json.loads(response.stdout)


class ProjectPickerTest(unittest.TestCase):
    def test_directory_selection_and_preflight_do_not_write(self):
        self.assertTrue(request({"path": ""})["folders"])
        # Windows puts its default temp directory under hidden AppData,
        # which is deliberately excluded from the picker.
        with tempfile.TemporaryDirectory(dir=Path.home()) as directory:
            parent = Path(directory).resolve()
            (parent / "A folder").mkdir()
            (parent / ".hidden").mkdir()
            (parent / "notes.txt").touch()
            result = request({"path": str(parent)})
            self.assertEqual(result["folders"], ["A folder"])
            self.assertTrue(request({"path": str(parent), "new_id": "new-project"})["ok"])
            self.assertFalse((parent / "new-project").exists())
            (parent / "new-project").mkdir()
            self.assertFalse(request({"path": str(parent), "new_id": "new-project"})["ok"])
            self.assertFalse(request({"path": str(parent / ".hidden")})["ok"])
            self.assertFalse(request({"path": str(parent / "notes.txt")})["ok"])

    def test_a_project_link_in_the_outside_records_folder_is_in_use(self):
        source = Path(__file__).parents[2]
        with tempfile.TemporaryDirectory(dir=Path.home()) as directory:
            base = Path(directory).resolve()
            root, home, parent = base / "checkout", base / "live records", base / "projects"
            parent.mkdir()
            (home / "orgs" / "taken").mkdir(parents=True)
            (home / "default" / "data").mkdir(parents=True)
            for name in ("dashboard/server/pickFolder.py", "packages/pipeline/src/pipeline/records_location.py"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source / name, root / name)
            setting = {"tool": "realityrode-records", "schema": 1, "id": "a" * 32}
            (home / "records-home.json").write_text(json.dumps(setting))
            (root / ".records-location.json").write_text(json.dumps({**setting, "home": str(home)}))
            self.assertFalse(request({"path": str(parent), "new_id": "taken"}, root)["ok"])
            self.assertTrue(request({"path": str(parent), "new_id": "free"}, root)["ok"])
            self.assertFalse(request({"path": str(home / "orgs"), "new_id": "free"}, root)["ok"])

    def test_refuses_nonlocal_or_extra_arguments(self):
        for payload in [{"path": "relative"}, {"path": "//example.invalid/share"},
                        {"path": "../project"}, {"path": "", "extra": 1},
                        {"path": "", "new_id": None}, {"path": None}]:
            self.assertFalse(request(payload)["ok"])


if __name__ == "__main__":
    unittest.main()
