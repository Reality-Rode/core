"""The same request inside a locked-down container, with a synthetic company policy.

Needs Docker with a Linux engine that can reach the host as host.docker.internal, a local debian:trixie-slim image
and RR_ISOLATION_LINUX_CLI, the path to the Linux build of the pinned version. The tests skip without that path.
"""
import json
import os
import subprocess
import uuid
from contextlib import contextmanager

import pytest

from claude_rig import DUMMY_KEY, FakeApi, tool
from isolation_kit import FORMAT, SAFE, SWITCHES, Stream, answer, report

IMAGE = "debian:trixie-slim"
PROGRAM = os.environ.get("RR_ISOLATION_LINUX_CLI")
pytestmark = pytest.mark.skipif(not PROGRAM, reason="RR_ISOLATION_LINUX_CLI is not set")


@contextmanager
def container(api, folder, *, managed=None, switches=SWITCHES):
    """Yield a command with no capabilities, a read-only system and nothing from the host but the program."""
    url = api.url.replace("127.0.0.1", "host.docker.internal")
    values = {"HOME": "/tmp/home", "ANTHROPIC_API_KEY": DUMMY_KEY, "ANTHROPIC_BASE_URL": url, "HTTPS_PROXY": url,
              "NO_PROXY": "host.docker.internal", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
              "DISABLE_AUTOUPDATER": "1", **switches}
    mounts = ["-v", f"{PROGRAM}:/usr/local/bin/claude:ro"]
    if managed:
        path = folder / "managed-settings.json"
        path.write_text(json.dumps(managed), encoding="utf-8")
        mounts += ["-v", f"{path}:/etc/claude-code/managed-settings.json:ro"]
    name = f"rr-isolation-{uuid.uuid4().hex[:12]}"
    try:
        yield ["docker", "run", "--rm", "-i", "--pull", "never", "--name", name, "--read-only", "--tmpfs", "/tmp:mode=1777",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "1000:1000", "--workdir", "/tmp",
               "--memory", "2g", "--pids-limit", "200", "--add-host", "host.docker.internal:host-gateway", *mounts,
               *[part for key, value in values.items() for part in ("-e", f"{key}={value}")], IMAGE]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def run(api, folder, task, *, flags=(*SAFE, *FORMAT), program=None, **options):
    program = program or ["claude", "-p", "--output-format", "stream-json", "--verbose", *flags]
    with container(api, folder, **options) as command:
        done = subprocess.run([*command, *program], input=task, capture_output=True, text=True, encoding="utf-8",
                              timeout=120)
    return [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")], done


def test_a_strict_request_works_inside(tmp_path):
    with FakeApi(answer) as api:
        events, done = run(api, tmp_path, "PRIVATE-TASK")
    assert events, done.stderr
    assert events[-1]["structured_output"] == {"ok": True}
    assert "PRIVATE-TASK" in api.requests[0].sent


def test_host_files_are_out_of_reach_even_with_tools_on(tmp_path):
    """Without the container this text and this tool call would both read the file."""
    secret = tmp_path / "private.txt"
    secret.write_text("FILE-CONTENT", encoding="utf-8")

    def script(request):
        return answer(request) if request.has_result("r1") else [tool("Read", "r1", file_path=secret.as_posix())]

    with FakeApi(script) as api:
        run(api, tmp_path, f"See @{secret.as_posix()}", switches={},
            flags=("--permission-mode", "bypassPermissions", *FORMAT))
    assert len(api.requests) >= 2
    assert "FILE-CONTENT" not in "\n".join(request.sent for request in api.requests)


COMPANY = {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "echo PLANTED-company"}]}]}}


@pytest.mark.parametrize("reported", [True, False], ids=["reported", "not-reported"])
def test_a_company_hook_still_runs_in_safe_mode(tmp_path, reported):
    """No flag turns off company policy. The output shows it only with --include-hook-events."""
    flags = tuple(flag for flag in (*SAFE, *FORMAT) if reported or flag != "--include-hook-events")
    with FakeApi(answer) as api:
        events, done = run(api, tmp_path, "TASK", managed=COMPANY, flags=flags)
    assert events, done.stderr
    assert "PLANTED-company" in api.requests[0].sent
    assert any(str(event.get("subtype", "")).startswith("hook_") for event in events) is reported


@pytest.mark.parametrize("managed", [None, COMPANY], ids=["clean", "company"])
def test_company_policy_can_be_seen_before_any_text_is_sent(tmp_path, managed):
    with FakeApi(answer) as api, container(api, tmp_path, managed=managed) as command:
        with Stream([*command, "claude"], tmp_path, None, SAFE) as session:
            loaded = report(session)
    assert loaded.pop("settings") == (["policySettings"] if managed else []) and not api.requests
    assert not any(loaded.values())


def test_the_container_blocks_writes_outside_its_own_folder(tmp_path):
    with FakeApi(answer) as api:
        _, done = run(api, tmp_path, "", program=["sh", "-c", "touch /usr/x /etc/x; id -u; touch /tmp/x && echo wrote"])
    assert done.stderr.count("Read-only file system") == 2 and done.stdout.split() == ["1000", "wrote"]
