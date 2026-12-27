"""Use a temporary Codex log so tests never read the developer's own chats."""
import json
import pytest


@pytest.fixture(autouse=True)
def codex_test_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("test-codex")
    thread = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("CODEX_THREAD_ID", thread)
    path = home / "sessions" / f"rollout-test-{thread}.jsonl"
    path.parent.mkdir(parents=True)
    usage = dict(input_tokens=10, cached_input_tokens=3, output_tokens=2, reasoning_output_tokens=1)
    path.write_text("\n".join(json.dumps(dict(type="event_msg", timestamp="2026-01-01", payload=p))
        for p in [dict(type="task_started", turn_id="test-turn"),
                  dict(type="token_count", info=dict(total_token_usage=usage))]))
    return path
