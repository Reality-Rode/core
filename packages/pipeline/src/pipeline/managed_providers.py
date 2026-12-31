"""The programs that may run a managed workflow step, and the exact terms for each.

A step keeps the provider it was assigned. Nothing here chooses or switches one.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from .workflow_spec import WorkflowContractError

Record = dict[str, object]
CAPABILITIES = ("fresh_thread", "tool_denial", "structured_result")
_DETAILS = ("executable_id", "approved_arguments", "capabilities")


class ManagedConnection(Protocol):
    """One probed connection. A turn returns a validated result, never file access."""

    def status(self) -> Record: ...

    def probe(self, *, synthetic_input: str, timeout_seconds: int) -> Record: ...

    def run_turn(
        self, *, role_pack: str, task_input: str, output_schema: dict,
        validate_result: Callable[[Mapping[str, object]], dict], timeout_seconds: int,
        images: tuple[bytes, ...] = (), before_send: Callable[[], None] | None = None,
    ) -> Record: ...


@dataclass(frozen=True)
class ManagedProvider:
    provider_id: str
    transport_kind: str
    auth_mode: str
    executable_id: str
    approved_arguments: tuple[str, ...]
    pack_provider: str  # Selects the role pack's model hint.
    connect: Callable[[Record], AbstractContextManager[ManagedConnection]]
    probe_seconds: int = 30
    opt_in: bool = False  # The operator must name it in the private access file first.


def _codex(binding: Record) -> AbstractContextManager[ManagedConnection]:
    from .codex_provider import CodexProvider

    return CodexProvider(binding)


def _claude(binding: Record) -> AbstractContextManager[ManagedConnection]:
    from .claude_provider import ClaudeProvider

    return ClaudeProvider(binding)


CODEX = ManagedProvider(
    provider_id="codex-local", transport_kind="app_server_stdio", auth_mode="managed_oauth",
    executable_id="approved-codex-cli", approved_arguments=("app-server",), pack_provider="openai", connect=_codex,
)
CLAUDE = ManagedProvider(
    provider_id="claude-local", transport_kind="claude_stream_json", auth_mode="own_sign_in",
    executable_id="approved-claude-cli", approved_arguments=("-p", "--input-format", "stream-json"),
    pack_provider="anthropic", connect=_claude, probe_seconds=90, opt_in=True,
)
PROVIDERS = {provider.provider_id: provider for provider in (CODEX, CLAUDE)}
LIVE_TRANSPORTS = tuple(provider.transport_kind for provider in PROVIDERS.values())


def live_provider(binding: Mapping[str, object]) -> ManagedProvider | None:
    """Return the provider only if the binding's identity, transport and sign-in all match it."""
    provider = next((item for item in PROVIDERS.values() if item.provider_id == binding.get("provider_id")), None)
    if (
        provider is None or binding.get("transport_kind") != provider.transport_kind
        or binding.get("auth_mode") != provider.auth_mode
    ):
        return None
    return provider


def new_binding(provider: ManagedProvider, organization_id: str, model: str) -> Record:
    return {
        "organization_id": organization_id, "provider_id": provider.provider_id,
        "transport_kind": provider.transport_kind, "auth_mode": provider.auth_mode, "requested_model": model,
        "executable_id": provider.executable_id, "approved_arguments": list(provider.approved_arguments),
        "capabilities": list(CAPABILITIES),
    }


def check_live_binding(binding: Mapping[str, object]) -> Record:
    """Refuse any program, argument or capability outside the list. Return the checked details."""
    provider = next(item for item in PROVIDERS.values() if item.transport_kind == binding["transport_kind"])
    if binding.get("auth_mode") != provider.auth_mode:
        raise WorkflowContractError(f"REFUSE_AUTH_POLICY: {provider.provider_id} requires {provider.auth_mode}")
    if (
        binding.get("provider_id") != provider.provider_id or binding.get("executable_id") != provider.executable_id
        or binding.get("approved_arguments") != list(provider.approved_arguments)
    ):
        raise WorkflowContractError("REFUSE_PROVIDER: unapproved executable or arguments")
    capabilities = binding.get("capabilities")
    if (
        not isinstance(capabilities, list) or not all(capability in CAPABILITIES for capability in capabilities)
        or len(set(capabilities)) != len(CAPABILITIES)
    ):
        raise WorkflowContractError(
            "REFUSE_TOOL_ISOLATION: fresh thread, tool denial, and a structured result are required")
    return {field: binding[field] for field in _DETAILS}


def pack_provider(binding: Mapping[str, object] | None) -> str:
    """Offline runs keep the pack they have always had."""
    provider = live_provider(binding or {})
    return provider.pack_provider if provider else CODEX.pack_provider


def connect(binding: Record) -> AbstractContextManager[ManagedConnection]:
    provider = live_provider(binding)
    if provider is None:
        raise WorkflowContractError("REFUSE_PROVIDER: this provider cannot run a live step")
    return provider.connect(binding)
