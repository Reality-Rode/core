"""Which programs may run a managed step, and on what terms."""
import pytest

from pipeline import managed_providers as providers
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_engine import _provider
from pipeline.workflow_spec import WorkflowContractError

RUN = {"organization_id": "org"}
EVERY = pytest.mark.parametrize("name", sorted(providers.PROVIDERS))


def test_stored_codex_bindings_stay_valid():
    """Runs saved before the interface existed contain exactly this."""
    saved = {
        "organization_id": "org", "provider_id": "codex-local", "transport_kind": "app_server_stdio",
        "auth_mode": "managed_oauth", "requested_model": "model-1", "executable_id": "approved-codex-cli",
        "approved_arguments": ["app-server"], "capabilities": ["fresh_thread", "tool_denial", "structured_result"],
    }
    assert provider_binding("org", "codex-local", "model-1") == saved == _provider(RUN, saved)
    assert providers.live_provider(saved) is providers.CODEX and providers.pack_provider(saved) == "openai"


@EVERY
@pytest.mark.parametrize(("change", "code"), [
    ({"auth_mode": "offline"}, "REFUSE_AUTH_POLICY"),
    ({"provider_id": "other"}, "REFUSE_PROVIDER"),
    ({"executable_id": "other"}, "REFUSE_PROVIDER"),
    ({"approved_arguments": ["other"]}, "REFUSE_PROVIDER"),
    ({"approved_arguments": None}, "REFUSE_PROVIDER"),
    ({"transport_kind": "other"}, "REFUSE_PROVIDER"),
    ({"transport_kind": ["app_server_stdio"]}, "REFUSE_PROVIDER"),
    ({"transport_kind": "mock"}, "REFUSE_PROVIDER"),
    ({"capabilities": ["fresh_thread", "tool_denial"]}, "REFUSE_TOOL_ISOLATION"),
    ({"capabilities": ["fresh_thread", "tool_denial", "structured_result", "shell"]}, "REFUSE_TOOL_ISOLATION"),
    ({"extra": True}, "REFUSE_PROVIDER"),
])
def test_only_listed_terms_are_accepted(name, change, code):
    binding = provider_binding("org", name, "model-1")
    assert _provider(RUN, binding) == binding
    with pytest.raises(WorkflowContractError, match=f"^{code}"):
        _provider(RUN, {**binding, **change})


@EVERY
@pytest.mark.parametrize("field", ["provider_id", "transport_kind", "auth_mode"])
def test_a_mixed_binding_is_not_live(name, field):
    binding = {**provider_binding("org", name, "model-1"), field: "other"}
    assert providers.live_provider(binding) is None
    with pytest.raises(WorkflowContractError, match="^REFUSE_PROVIDER"):
        providers.connect(binding)


def test_offline_runs_are_not_live():
    binding = provider_binding("org", "mock")
    assert providers.live_provider(binding) is None and providers.pack_provider(binding) == "openai"
