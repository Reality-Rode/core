"""Exercise the same isolated helper the authenticated server invokes."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def request(payload):
    response = subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).parents[1] / "server/pickFolder.py")],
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

    def test_refuses_nonlocal_or_extra_arguments(self):
        for payload in [{"path": "relative"}, {"path": "//example.invalid/share"},
                        {"path": "../project"}, {"path": "", "extra": 1},
                        {"path": "", "new_id": None}, {"path": None}]:
            self.assertFalse(request(payload)["ok"])


if __name__ == "__main__":
    unittest.main()
