"""File-backed system of record."""

from pathlib import Path

from harness.verifier import FileSystemOfRecord, OutcomeVerifier
from harness.runner import EvalRunner


def test_file_sor_persists(tmp_path: Path):
    path = tmp_path / "sor.json"

    def agent(task: str, sor):
        sor.record("auth_policy", "oauth2")
        return {"status": "ok", "auth_policy": "oauth2"}

    sor = FileSystemOfRecord(path)
    runner = EvalRunner(verifier=OutcomeVerifier(sor))
    res = runner.run_single(agent, "t", expected={"auth_policy": "oauth2"})
    assert res.passed, res.reason
    assert path.exists()
    again = FileSystemOfRecord(path)
    assert again.get("auth_policy") == "oauth2"
