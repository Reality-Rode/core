"""Unit tests for pipeline.redaction."""

from __future__ import annotations

import time

from pipeline.redaction import redact_obj, redact_text


def test_redact_pem_private_key() -> None:
    pem = (
        "prefix\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEpAIBAAKCAQEAtokenbodyline1\n"
        "MIIEpAIBAAKCAQEAtokenbodyline2\n"
        "-----END RSA PRIVATE KEY-----\n"
        "suffix"
    )
    out = redact_text(pem)
    assert "[REDACTED_PEM_KEY]" in out
    assert "MIIEpAIBAAKCAQEA" not in out
    assert out.startswith("prefix\n")
    assert out.endswith("\nsuffix")


def test_redact_bearer_and_provider_keys() -> None:
    sample = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig "
        "openai=sk-proj-1234567890abcdef123456 "
        "xAI key xai-1234567890abcdef123456 "
        "gh=ghp_1234567890abcdefghij123456 "
        "pat=github_pat_1234567890_abcdefghij123456 "
        "aws=AKIAIOSFODNN7EXAMPLE"
    )
    out = redact_text(sample)
    assert "Bearer [REDACTED]" in out
    assert "eyJhbGci" not in out
    assert "sk-proj-" not in out
    assert "xai-" not in out
    assert "ghp_" not in out
    assert "github_pat_" not in out
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    # Idempotent on second pass
    assert redact_text(out) == out


def test_redact_env_assignments_preserves_key_and_non_secrets() -> None:
    sample = (
        "OPENAI_API_KEY=supersecretvalue123\n"
        "client_secret: 'my-client-secret-val'\n"
        "DB_PASSWORD=\x22p4ssw0rd!99\x22\n"
        "APP_ENV=production\n"
        "TOKEN=[REDACTED]\n"
    )
    out = redact_text(sample)
    assert "OPENAI_API_KEY=[REDACTED]" in out
    assert "client_secret: '[REDACTED]'" in out
    assert 'DB_PASSWORD="[REDACTED]"' in out
    assert "supersecretvalue123" not in out
    assert "my-client-secret-val" not in out
    assert "p4ssw0rd!99" not in out
    assert "APP_ENV=production" in out
    assert "TOKEN=[REDACTED]" in out


def test_redact_obj_recursive_and_primitives() -> None:
    payload = {
        "name": "run with Bearer abcdefgh12345678",
        "count": 42,
        "ok": True,
        "none": None,
        "nested": ["clean", {"key": "sk-test-1234567890abcdef"}],
        "tuple": ("AKIAIOSFODNN7EXAMPLE", 3.14),
    }
    out = redact_obj(payload)
    assert out["name"] == "run with Bearer [REDACTED]"
    assert out["count"] == 42
    assert out["ok"] is True
    assert out["none"] is None
    assert out["nested"] == ["clean", {"key": "[REDACTED]"}]
    assert out["tuple"] == ("[REDACTED]", 3.14)


def test_redact_text_linear_time_adversarial() -> None:
    adversarial = ("A" * 50000) + " SECRET_KEY=" + ("x" * 20000) + " -----BEGIN PRIVATE KEY----- " + ("B" * 50000)
    t0 = time.perf_counter()
    out = redact_text(adversarial)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5
    assert "[REDACTED_PEM_KEY]" in out


def test_policy_secrets_prose_is_not_redacted() -> None:
    prose = "policy-secrets: active role injection"
    assert redact_text(prose) == prose
    nl = chr(10)
    sample = nl.join([
        "API_KEY=supersecretvalue123",
        "DB_PASSWORD=p4ssw0rd!99",
        "SECRET_KEY=anothersecret99",
        'token: "ghp_1234567890abcdefghij123456"',
        "api_key: live-secret-value-42",
    ])
    out = redact_text(sample)
    assert "API_KEY=[REDACTED]" in out
    assert "DB_PASSWORD=[REDACTED]" in out
    assert "SECRET_KEY=[REDACTED]" in out
    assert 'token: "[REDACTED]"' in out
    assert "api_key: [REDACTED]" in out
    assert "supersecretvalue123" not in out
    assert "p4ssw0rd!99" not in out
    assert "anothersecret99" not in out
    assert "live-secret-value-42" not in out


def test_hyphenated_colon_secret_keys_are_redacted() -> None:
    cases = [
        "client-secret: leakedvalue123",
        "my-secret: leakedvalue123",
        "aws-secret-access-key: leakedvalue123",
    ]
    for sample in cases:
        out = redact_text(sample)
        assert "leakedvalue123" not in out, sample
        assert "[REDACTED]" in out, sample
    prose = "policy-secrets: active role injection"
    assert redact_text(prose) == prose


def test_policy_token_assignments_are_redacted() -> None:
    eq = redact_text("policy-token=leakedvalue123")
    assert "leakedvalue123" not in eq
    assert "policy-token=[REDACTED]" in eq
    quoted = redact_text('policy-token: "leakedvalue123"')
    assert "leakedvalue123" not in quoted
    assert "[REDACTED]" in quoted
    prose = "policy-secrets: active role injection"
    assert redact_text(prose) == prose
