"""Exercise the actual Git index and outgoing commit graph with synthetic records."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("publication_guard.py").resolve()
ZERO = "0" * 40


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", ".git/hooks")

    def run_cmd(self, *args, stdin="", ok=True):
        result = subprocess.run(args, input=stdin, cwd=self.path, text=True,
                                capture_output=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Publication blocked", result.stderr)
            self.assertNotIn("sample-value", result.stderr)
        return result.stdout.strip()

    def git(self, *args, **kwargs):
        return self.run_cmd("git", *args, **kwargs)

    def guard(self, *args, **kwargs):
        return self.run_cmd(sys.executable, "-I", "-B", str(SCRIPT), *args, **kwargs)

    def add(self, path, content="sample-value"):
        f = self.path / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(content, encoding="utf-8")
        self.git("add", "-f", "--", path)

    def test_forced_add_and_removal(self):
        self.add("data/role-runs.jsonl")
        self.guard("staged", ok=False)
        self.git("commit", "-qm", "legacy")
        self.git("rm", "--cached", "data/role-runs.jsonl")
        self.guard("staged")
        self.assertTrue((self.path / "data/role-runs.jsonl").exists())

    def test_rename(self):
        self.add("public.md")
        self.git("commit", "-qm", "base")
        self.git("mv", "public.md", "internal.private")
        self.guard("staged", ok=False)

    def test_installed_hook_and_allowed_files(self):
        self.guard("install")
        for path in ["data/.gitkeep", "data/production/.gitkeep", "data/sor.example.json",
                     "docs/guide.md", "packages/knowledge/src/knowledge/schema.py"]:
            self.add(path, "{}")
        self.git("commit", "-qm", "safe")
        self.add("Intelligence/plan.md")
        self.git("commit", "-qm", "unsafe", ok=False)

    def test_sensitive_shapes(self):
        for value in ['{"role_id":"test","pack_text":"sample-value"}',
                      '{"span_id":"1","trace_id":"2"}',
                      "# RR-PRIVATE: sample-value", "// RR-PROPRIETARY: sample-value",
                      "\ufeff# RR-PRIVATE: sample-value",
                      '\ufeff{"role_id":"a","pack_text":"sample-value"}']:
            self.add("renamed.txt", value)
            self.guard("staged", ok=False)

    def test_paths(self):
        for name in ["dashboard/public/data/export.json", "data/role-sessions/example.json",
                     "orgs/demo/knowledge/note.md", "a/proprietary/new.py",
                     "a/.env.example", "foo.rrpack.json", "traces/raw.txt", ".original-main-data/a",
                     "results/example.json", "nested/state.sqlite3-wal"]:
            self.add(name)
            self.guard("staged", ok=False)
            self.git("rm", "-q", "--cached", name)

    def test_intermediate_commit_new_and_existing_refs(self):
        self.add("docs/safe.md")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        self.add("private/bad.py")
        self.git("commit", "-qm", "bad")
        self.git("rm", "-q", "--cached", "private/bad.py")
        self.git("commit", "-qm", "removed")
        tip = self.git("rev-parse", "HEAD")
        for old in [ZERO, base]:
            self.guard("push", stdin=f"refs/heads/test {tip} refs/heads/test {old}\n", ok=False)
            self.guard("range", tip, old, ok=False)
        self.guard("push", stdin=f"(delete) {ZERO} refs/heads/test {tip}\n")
        self.guard("push", stdin=f"refs/heads/test {base} refs/heads/test {ZERO}\n")

    def test_custom_hook_directory_recognizes_private_copy(self):
        self.git("config", "core.hooksPath", ".custom-hooks")
        self.guard("install")
        private = self.path / "sibling"
        self.git("init", "-q", str(private))
        (private / "idea.txt").write_text("sample-value", encoding="utf-8")
        self.git("-C", str(private), "add", "idea.txt")
        (self.path / ".custom-hooks" / "private-source").write_text(str(private), encoding="utf-8")
        self.add("public.txt")
        self.git("commit", "-qm", "copy", ok=False)

    def test_private_checkout_allows_marked_source_but_rejects_records(self):
        self.add("model.py", "# RR-PRIVATE: sample-value")
        self.guard("staged", "--private-repository")
        self.add("records.json", '{"session_id":"a","role_id":"b","task":"sample-value"}')
        self.guard("staged", "--private-repository", ok=False)


if __name__ == "__main__":
    unittest.main()
