"""Claude Code token use: conversion, attribution, cost, the receiver and the watchdog warning."""
import http.client
import io
import json
import sys
import threading

import pytest

from pipeline import claude_receiver, claude_usage, usage
from pipeline.economics import price
from test_claude_hook import SESSION, host  # noqa: F401 - a fixture

AGENT = "a1b2c3"
OPUS = {"input": 4, "output": 20, "cached": .2, "cache_write_5m": 5, "cache_write_1h": 8}
HAIKU = {"input": .1, "output": .5, "cached": .01, "cache_write_5m": .125, "cache_write_1h": .2}
START = 1_798_664_000


def event(sequence, *, at=START, session=SESSION, agent=None, model="claude-opus-5-6", tokens=(1, 0, 0, 0, 1), **extra):
    """One request as Claude Code 2.1.358 sends it. Tokens are input, cache read, 5-minute and 1-hour write, output."""
    plain, read, short, long, output = tokens
    found = {
        "user.email": "person@example.com", "session.id": session, "event.name": "api_request", "event.sequence": sequence,
        "event.timestamp": claude_usage.datetime.fromtimestamp(at, claude_usage.timezone.utc).isoformat().replace("+00:00", "Z"),
        "anthropic.provider": "firstParty", "model": model, "canonical_model": model, "speed": "normal",
        "query_source": "agent:builtin:general-purpose" if agent else "repl_main_thread",
        "input_tokens": plain, "cache_read_tokens": read, "cache_creation_tokens": short + long,
        "cache_creation_5m_tokens": short, "cache_creation_1h_tokens": long, "output_tokens": output, **extra,
    }
    if agent:
        found["agent_id"] = agent
    kind = {str: "stringValue", int: "intValue"}
    return {"attributes": [{"key": key, "value": {kind[type(value)]: value}} for key, value in found.items()]}


def body(*events):
    return {"resourceLogs": [{"scopeLogs": [{"logRecords": list(events)}]}]}


WORK = (
    event(1, tokens=(100, 0, 900, 100, 10)),
    event(2, at=START + 1, tokens=(20, 1000, 0, 30, 5)),
    event(3, at=START + 2, agent=AGENT, model="claude-haiku-4-5", tokens=(7, 0, 50, 0, 3)),
)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    """Collect usage for synthetic sessions."""
    data = tmp_path / "data"
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    (data / "experiments").mkdir(parents=True)
    (data / "experiments" / "pricing-anthropic.json").write_text(json.dumps(
        {"rates": {"claude-opus-5-6": OPUS, "claude-haiku-4-5": HAIKU}}))

    def session(name, agent=None, since=START, **state):
        (data / "role-sessions").mkdir(exist_ok=True)
        (data / "role-sessions" / f"{name}.json").write_text(json.dumps({
            "task": name, "role_id": "role-implementer", "workflow_run_id": SESSION, "turn": 1,
            "meter": {"source": "unavailable", "id": None},
            "claude_usage": {"session": SESSION, "agent": agent, "since": since}, **state}))

    def collect():
        found = usage.collect(tmp_path, data_dir=data)
        return {(row["sessions"][0], row["model"]): row for row in found["rows"]}, found["missing"]

    collect.session, collect.data = session, data
    return collect


def test_totals_and_cost_match_hand_worked_numbers(ledger):
    ledger.session("main")
    ledger.session("child", AGENT)
    assert claude_usage.save_events(ledger.data, body(*WORK)) == (3, 0)
    rows, missing = ledger()
    main, child = rows["main", "claude-opus-5-6"], rows["child", "claude-haiku-4-5"]
    # Input 100+900+100 and 20+1000+30. Dollars 400+4500+800+200 and 80+200+240+100, per million.
    assert main["usage"] == {"input": 2150, "cached": 1000, "cache_write": 1030, "cache_write_5m": 900, "cache_write_1h": 130,
                             "output": 15, "uncached": 1150, "reasoning": None, "other_output": 15, "total": 2165}
    assert main["cost"] == pytest.approx(6520e-6) and main["calls"] == 2
    assert child["usage"]["total"] == 60 and child["cost"] == pytest.approx(8.45e-6)
    # The child is in the parent's workflow total once.
    assert sum(row["usage"]["total"] for row in rows.values() if row["workflow_run_ids"] == [SESSION]) == 2225
    assert missing == [] and len(rows) == 2


def test_a_named_organization_gets_a_cost_from_the_published_prices(ledger, tmp_path):
    ledger.session("main")
    organization = tmp_path / "orgs" / "studio" / "data"
    organization.mkdir(parents=True)
    (ledger.data / "role-sessions").rename(organization / "role-sessions")
    claude_usage.save_events(organization, body(WORK[0], WORK[1]))
    found = usage.collect(tmp_path, data_dir=organization)
    assert [row["cost"] for row in found["rows"]] == [pytest.approx(6520e-6)]
    assert [item["provider"] for item in found["pricing"]] == ["anthropic"]


def test_a_repeated_export_counts_once(ledger):
    ledger.session("main")
    for _ in range(2):
        claude_usage.save_events(ledger.data, body(WORK[0]))
    assert ledger()[0]["main", "claude-opus-5-6"]["usage"]["total"] == 1110


def test_each_task_and_an_unadmitted_agent_get_their_own_requests(ledger):
    ledger.session("first")
    ledger.session("second", since=START + 1.5)
    claude_usage.save_events(ledger.data, body(*WORK))
    rows, _ = ledger()
    assert rows["first", "claude-opus-5-6"]["usage"]["total"] == 2165
    assert rows["second", "claude-haiku-4-5"]["usage"]["total"] == 60


def test_missing_telemetry_is_unavailable_and_never_zero(ledger):
    ledger.session("main")
    rows, missing = ledger()
    assert rows["main", None]["usage"] is None and rows["main", None]["cost"] is None
    assert rows["main", None]["status"] == "unavailable" and missing == ["main"]


@pytest.mark.parametrize("change", [
    {"cache_creation_5m_tokens": 0}, {"speed": "fast"}, {"anthropic.provider": "bedrock"},
])
def test_cost_is_unknown_when_the_price_is(ledger, change):
    ledger.session("main")
    claude_usage.save_events(ledger.data, body(event(1, tokens=(100, 0, 900, 100, 10), **change)))
    [row] = ledger()[0].values()
    assert row["usage"]["total"] == 1110 and row["cost"] is None


def test_a_long_prompt_has_no_cost_when_it_has_another_price(ledger):
    prices = ledger.data / "experiments" / "pricing-anthropic.json"
    prices.write_text(json.dumps({"rates": {"claude-haiku-4-5": {**HAIKU, "max_prompt": 100_000}}}))
    ledger.session("main")
    claude_usage.save_events(ledger.data, body(event(1, model="claude-haiku-4-5", tokens=(100_000, 0, 0, 0, 0))))
    [row] = ledger()[0].values()
    assert row["cost"] == pytest.approx(.01) and "longest_prompt" not in row
    claude_usage.save_events(ledger.data, body(event(2, model="claude-haiku-4-5", tokens=(100_001, 0, 0, 0, 0))))
    [row] = ledger()[0].values()
    assert row["usage"]["total"] == 200_001 and row["cost"] is None


def test_providers_keep_their_own_rows(ledger):
    ledger.session("main")
    claude_usage.save_events(ledger.data, body(event(1), event(2, **{"anthropic.provider": "bedrock"})))
    found = usage.collect(ledger.data.parent, data_dir=ledger.data)["rows"]
    assert len({row["id"] for row in found}) == 2 and sorted(row["cost"] is None for row in found) == [False, True]


def test_a_line_cut_off_by_a_crash_loses_only_itself(ledger):
    claude_usage.save_events(ledger.data, body(event(1)))
    [file] = claude_usage.folder(ledger.data).iterdir()
    file.write_bytes(file.read_bytes() + b'{"at":17')
    claude_usage.save_events(ledger.data, body(event(2)))
    assert [item["sequence"] for item in claude_usage.requests(ledger.data, SESSION)] == [1, 2]


def test_cache_writes_need_their_own_prices():
    counts = {"input_tokens": 1100, "cached_input_tokens": 0, "output_tokens": 10, "cache_write_tokens": 1000,
              "cache_write_5m_tokens": 900, "cache_write_1h_tokens": 100}
    old = {name: OPUS[name] for name in ("input", "output", "cached")}
    assert price(counts, OPUS) == pytest.approx(5900e-6) and price(counts, old) is None
    # Without cache writes nothing changes.
    assert price({"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 10}, old) == pytest.approx(410e-6)


def _result(**changes):
    used = {"inputTokens": 120, "outputTokens": 15, "cacheReadInputTokens": 1000, "cacheCreationInputTokens": 1030,
            "cacheCreationEphemeral5mInputTokens": 900, "cacheCreationEphemeral1hInputTokens": 130,
            "canonicalModel": "claude-opus-5-6", "provider": "firstParty", **changes}
    return {"type": "result", "session_id": SESSION, "total_cost_usd": 1, "usage": {"speed": "standard"},
            "modelUsage": {"claude-opus-5-6[1m]": used}}


def test_a_print_result_gives_the_same_numbers_and_the_last_one_counts(ledger, monkeypatch, capsys):
    ledger.session("main")
    ledger.session("child", AGENT)
    lines = [{"type": "system"}, _result(inputTokens=1), _result()]
    for text in (json.dumps(_result(inputTokens=5)), "\n".join(map(json.dumps, lines))):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text.encode())))
        assert claude_usage.main([f"--data-dir={ledger.data}", "result"]) == 0
    rows, missing = ledger()
    [row] = rows.values()
    assert row["usage"]["total"] == 2165 and row["cost"] == pytest.approx(6520e-6)
    assert row["sessions"] == ["main", "child"] and missing == []
    # Telemetry that covers as much is more exact, and is not added to the result.
    claude_usage.save_events(ledger.data, body(*WORK))
    assert sum(row["usage"]["total"] for row in ledger()[0].values()) == 2225


def test_requests_after_a_saved_result_are_added(ledger, monkeypatch):
    ledger.session(SESSION)
    result = _result()
    result["modelUsage"]["claude-opus-5-6"] = dict(result["modelUsage"]["claude-opus-5-6[1m]"])
    claude_usage.save_result(ledger.data, result)
    later = claude_usage.datetime.now().timestamp() + 60
    claude_usage.save_events(ledger.data, body(event(1), *(event(n, at=later + n, tokens=(5000, 0, 0, 0, 0)) for n in (2, 3))))
    found = usage.collect(ledger.data.parent, data_dir=ledger.data)["rows"]
    # Both names of one model are in one row, and the request before the result is already in it.
    assert sorted(row["usage"]["total"] for row in found) == [4330, 10_000] and len({row["id"] for row in found}) == 2


def test_commands_find_the_organization_folder(tmp_path, monkeypatch, capsys):
    from pipeline import org_context

    asked = []
    monkeypatch.setattr(org_context, "resolve_org", lambda root, org: asked.append(org) or type("Paths", (), {"data_dir": tmp_path}))
    for arguments in (["result"], ["--org", "acme", "result"]):
        # Windows PowerShell can put a byte order mark in front.
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"\xef\xbb\xbf" + json.dumps(_result()).encode())))
        assert claude_usage.main(arguments) == 0
    assert asked == ["default", "acme"] and len(list(claude_usage.folder(tmp_path).iterdir())) == 1


@pytest.mark.parametrize("text", ["", "{}", "[]", json.dumps({"type": "result", "session_id": "../x", "modelUsage": {"m": {}}})])
def test_a_wrong_result_is_refused(ledger, monkeypatch, text):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text.encode())))
    assert claude_usage.main([f"--data-dir={ledger.data}", "result"]) == 1
    assert not claude_usage.folder(ledger.data).exists()


@pytest.fixture
def receiver(tmp_path):
    with claude_receiver.Receiver(tmp_path / "data", 0) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()

        def send(content, path="/v1/logs", **headers):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            connection.request("POST", path, content if isinstance(content, bytes) else json.dumps(content).encode(),
                               {"Content-Type": "application/json", **headers})
            status = connection.getresponse().status
            connection.close()
            return status

        send.data, send.address = tmp_path / "data", server.server_address
        yield send
        server.shutdown()
        thread.join()


def test_the_receiver_keeps_only_numbers_and_ids(receiver):
    prompt = {"attributes": [{"key": "event.name", "value": {"stringValue": "user_prompt"}},
                             {"key": "prompt", "value": {"stringValue": "SECRET"}}]}
    assert receiver(body(prompt, *WORK)) == 200 and receiver.address[0] == "127.0.0.1"
    [file] = claude_usage.folder(receiver.data).iterdir()
    saved = file.read_text()
    assert "SECRET" not in saved and "person@example.com" not in saved
    assert set(json.loads(saved.splitlines()[0])) == {
        "at", "sequence", "agent", "conversation", "model", "provider", "fast", "input", "cached", "cache_write",
        "cache_write_5m", "cache_write_1h", "output"}


def test_the_receiver_refuses_web_pages_and_bad_input(receiver):
    assert receiver(body(*WORK), Origin="https://example.com") == 403
    assert receiver(body(*WORK), Host="example.com:4319") == 403
    assert receiver(body(*WORK), path="/v1/traces") == 404
    assert receiver(body(*WORK), **{"Content-Type": "text/plain"}) == 415
    assert receiver(b"not json") == receiver([]) == receiver({"resourceLogs": None}) == 400
    assert receiver(body(event(1, session="../../escape"), event(2, input_tokens="many"), event(3, input_tokens="1" + "0" * 400),
                         *(event(4, **{"event.timestamp": time}) for time in (
                             "9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+00:00", "0001-01-01T00:00:00")))) == 200
    folder = claude_usage.folder(receiver.data)
    assert not folder.exists() or list(folder.iterdir()) == []


def test_the_receiver_names_its_folder_only_to_local_programs(receiver, tmp_path):
    port = receiver.address[1]
    assert claude_receiver.serving(port) == claude_receiver.folder_id(receiver.data)
    assert claude_receiver.folder_id(tmp_path / "other") != claude_receiver.folder_id(receiver.data)
    for path, headers, status in (("/v1/realityrode", {"Host": "example.com"}, 403),
                                  ("/v1/realityrode", {"Origin": "https://example.com"}, 403), ("/", {}, 404)):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", path, headers=headers)
        reply = connection.getresponse()
        assert reply.status == status and reply.read() == b"{}"
        connection.close()
    assert receiver({}, path="/v1/realityrode/stop", Origin="https://example.com") == 403
    assert receiver({}, path="/v1/realityrode/stop", **{"Content-Type": "text/plain"}) == 415
    assert claude_receiver.serving(port) and not receiver.data.exists()


def test_the_printed_settings_turn_all_content_off(capsys):
    assert claude_usage.main(["settings", "--port", "5000"]) == 0
    env = json.loads(capsys.readouterr().out)["env"]
    assert env["OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"] == "http://127.0.0.1:5000/v1/logs"
    assert {value for name, value in env.items() if name.startswith("OTEL_LOG_")} == {"0"}


def _grow(host, sequence, size, **extra):
    now = claude_usage.datetime.now().timestamp()
    claude_usage.save_events(host.data, body(event(sequence, at=now, tokens=(size, 0, 0, 0, 1), **extra)))
    return host.edit(call=f"call-{sequence}")


def test_a_session_that_grows_too_large_is_warned_through_a_hook(host):  # noqa: F811
    host.prompt()
    assert _grow(host, 1, 60_000) == {}
    warned = _grow(host, 2, 105_000)
    assert "watchdog" in warned["systemMessage"] and "105,000 tokens" in warned["hookSpecificOutput"]["additionalContext"]
    # The same warning is not repeated, and neither a title request nor the running total counts as context.
    assert _grow(host, 3, 120_000) == {}
    assert _grow(host, 4, 900_000, query_source="generate_session_title") == {}
    assert "/compact" in _grow(host, 5, 155_000)["systemMessage"]
    assert host.session()["watchdog"]["reset_required"] is True
    host.fire("SessionStart", source="compact")
    # The latest request is still the one before compaction. It must not set the limit off again.
    assert host.edit(call="after") == {} and "watchdog" not in json.dumps(host.prompt("Go on"))
    assert not host.session()["watchdog"]["reset_required"]
    assert _grow(host, 6, 20_000) == {}
    assert "watchdog" in _grow(host, 7, 101_000)["systemMessage"]


def test_an_agent_without_an_id_does_not_count_as_the_conversation(host):  # noqa: F811
    host.prompt()
    assert _grow(host, 1, 160_000, query_source="agent:builtin:general-purpose") == {}


def test_a_refusal_is_reported_once(host):  # noqa: F811
    host.prompt()
    path = host.data / "role-sessions" / f"{SESSION}.json"
    path.unlink()
    assert "systemMessage" in _grow(host, 1, 60_000)
    assert host.edit(call="again") == {}


def test_a_named_organization_reads_its_own_folder(tmp_path, monkeypatch):
    from pipeline import claude_hook, org_context

    monkeypatch.setattr(org_context, "resolve_org", lambda root, org: type("Paths", (), {"data_dir": tmp_path / org}))
    adapter = claude_hook.Adapter(type("Args", (), {"org": "acme", "data_dir": None, "knowledge_dir": None, "launcher": None}))
    assert adapter.usage_data() == tmp_path / "acme"


def test_a_record_names_the_meter_and_works_without_one(host):  # noqa: F811
    host.prompt()
    host.edit()
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    assert host.runs()[0]["usage_status"] == "unavailable" and host.runs()[0]["meter"]["id"] is None
    _grow(host, 1, 500)
    host.command("complete", "--session", SESSION, "--outcome", "unknown")
    assert host.runs()[1]["usage_status"] == "available"
    assert host.runs()[1]["meter"] == {"source": "claude-code", "id": SESSION}
