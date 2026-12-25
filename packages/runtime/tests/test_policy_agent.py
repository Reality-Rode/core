"""Policy agent unit tests (knowledge optional)."""

from realityrode_runtime.policy_agent import policy_agent


class _Mem:
    def __init__(self):
        self.state = {}

    def record(self, key, value):
        self.state[key] = value

    def get(self, key):
        return self.state.get(key)


def test_auth_records_sor():
    sor = _Mem()
    out = policy_agent("external API auth", sor)
    assert out["status"] == "ok"
    assert "auth_policy" in sor.state
    assert out["auth_policy"] == sor.state["auth_policy"]
