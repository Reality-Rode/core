"""Managed Studio model catalog. Owned by the serial, local Studio worker."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path

from . import studio_preferences
from .codex_provider import CodexProvider, UNCONFIGURED_MODEL, valid_model_id
from .studio_providers.base import GenerationProvider, ModelChoice
from .studio_providers.codex import CodexGeneration
from .studio_providers.claude_cli import CLAUDE_CLI, ClaudeCli
from .studio_providers.claude_code import CLAUDE, MODELS, ClaudeSessions
from .studio_providers.schema_checks import check_schema
from .workflow_controller import provider_binding

CODEX = "codex-local"
GEMINI = "gemini"
MANAGED = (CODEX, GEMINI, CLAUDE_CLI, CLAUDE)
SELECTION = frozenset(("provider", "model", "choice", "revision"))


class StudioConnections:
    def __init__(self, repo: Path, codex_factory: Callable[[dict], CodexProvider], gemini=None, claude_cli=None):
        self.repo = repo
        self.codex_factory = codex_factory
        self.codex: dict[str, CodexGeneration] = {}
        self._gemini = gemini
        self.claude = ClaudeSessions()
        self.claude_cli = claude_cli or ClaudeCli()
        self.login_owner: str | None = None
        self.gemini_browser: str | None = None
        self.login_deadline = 0.0
        self.catalogs: dict[tuple[str, str], dict[str, ModelChoice]] = {}

    @property
    def gemini(self):
        if self._gemini is None:
            from .studio_providers.gemini import GeminiProvider

            self._gemini = GeminiProvider()
        return self._gemini

    def _forget(self, provider: str) -> None:
        for key in list(self.catalogs):
            if key[1] == provider:
                del self.catalogs[key]

    def reset_codex(self) -> None:
        self._forget(CODEX)
        for connection in self.codex.values():
            connection.close()
        self.codex.clear()

    def disconnect_codex(self) -> None:
        self.reset_codex()
        studio_preferences.set_codex_disconnected(self.repo, True)

    def reconnect_codex(self) -> None:
        if studio_preferences.codex_disconnected(self.repo):
            studio_preferences.set_codex_disconnected(self.repo, False)

    def require_codex(self) -> None:
        if studio_preferences.codex_disconnected(self.repo):
            raise ValueError("REFUSE_SIGNED_OUT")

    def close(self) -> None:
        self.claude.close()
        self.claude_cli.close()
        self.reset_codex()
        if self._gemini is not None:
            self._gemini.close()
        self._forget(GEMINI)
        self.login_owner = None

    def _client(self, org: str, provider: str) -> GenerationProvider:
        if provider == GEMINI:
            return self.gemini
        if provider == CLAUDE_CLI:
            return self.claude_cli
        if provider != CODEX:
            raise ValueError("REFUSE_PROVIDER")
        self.require_codex()
        if org not in self.codex:
            binding = provider_binding(org, CODEX, UNCONFIGURED_MODEL)
            self.codex[org] = CodexGeneration(self.codex_factory(binding))
        return self.codex[org]

    def expire_login(self) -> None:
        if self.login_owner is not None and time.monotonic() >= self.login_deadline:
            self.login_owner = None
            try:
                self.gemini.cancel_login()
            except ValueError:
                self.gemini.close()
                self._forget(GEMINI)

    def owns_gemini(self, browser: str) -> bool:
        # The public index bearer alone does not identify the tab that
        # authorized OAuth. Release the binding only after pending login and
        # any previous access session have both ended.
        if self.gemini_browser and self.login_owner is None and not self.gemini.revision:
            self.gemini_browser = None
        return not self.gemini_browser or self.gemini_browser == browser

    def gemini_login(self, org: str, command: str, browser: str) -> dict:
        if command == "provider/login/start":
            if self.login_owner is not None:
                raise ValueError("REFUSE_LOGIN_PENDING")
            if not browser:
                raise ValueError("REFUSE_GEMINI_SESSION")
            login = self.gemini.start_login()
            self.gemini_browser = browser
            self.login_owner = org
            self.login_deadline = time.monotonic() + 180
            return {"authorization_url": login["authorization_url"], "login_pending": True}
        if command == "provider/disconnect":
            if self.login_owner not in (None, org):
                raise ValueError("REFUSE_LOGIN_PENDING")
            self.login_owner = None
            self._forget(GEMINI)
            self.gemini.close()
        elif command in ("provider/login/cancel", "provider/login/poll"):
            if org != self.login_owner:
                raise ValueError("REFUSE_LOGIN_MISSING")
            if command == "provider/login/cancel":
                self.login_owner = None
                self.gemini.cancel_login()
            else:
                try:
                    self.gemini.wait_login(timeout_seconds=1)
                except ValueError as exc:
                    if str(exc) == "REFUSE_TIMEOUT":
                        return {"login_pending": True}
                    self.login_owner = None
                    raise
                self.login_owner = None
                self._forget(GEMINI)
        else:
            raise ValueError("REFUSE_REQUEST")
        return {"login_pending": False}

    def setup_gemini(self, org: str, payload: dict) -> dict:
        from .studio_providers.gemini_setup import install_client

        if self.login_owner is not None:
            raise ValueError("REFUSE_LOGIN_PENDING")
        result = install_client(org, payload)
        self._forget(GEMINI)
        return result

    def _row(self, org: str, provider: str, login_owner: str | None) -> dict:
        key = (org, provider)
        row = {"provider": provider, "installed": True, "signed_in": False, "models": [],
               "login_pending": org == login_owner, "refusal": None}
        if login_owner:
            row["refusal"] = "REFUSE_LOGIN_PENDING"
            return row
        try:
            client = self._client(org, provider)
            report = client.status()
            if provider == GEMINI and report["states"]["signed_in"]:
                report = self.gemini.refresh()
            states = report["states"]
            if provider == GEMINI:
                row["client_managed"] = report.get("client_managed") is True
            if provider == CLAUDE_CLI:
                row["billing"] = report["billing"]
            row.update(installed=states["installed"], signed_in=states["signed_in"], refusal=report["refusal"])
            if not states["signed_in"] or report["refusal"] or not client.revision:
                self.catalogs.pop(key, None)
                if states["signed_in"] and not row["refusal"]:
                    row["refusal"] = "REFUSE_AUTH_POLICY"
                return row
            old = self.catalogs.get(key, {})
            catalog = {}
            for model in report["available_models"]:
                if not valid_model_id(model):
                    continue
                item = old.get(model)
                if not item or item.revision != client.revision:
                    item = ModelChoice(provider, model, client.revision)
                if isinstance(client, CodexGeneration) and model != client.tested_model:
                    item.invalidate()
                catalog[model] = item
            self.catalogs[key] = catalog
            row["models"] = [{**item.selection, "verified": item.verified} for item in catalog.values()]
        except Exception as exc:
            # One unavailable provider must not hide alternatives or leak diagnostics.
            self.catalogs.pop(key, None)
            code = str(exc) if isinstance(exc, ValueError) else ""
            row.update(signed_in=False, refusal=code if re.fullmatch("REFUSE_[A-Z_]+", code) else "REFUSE_BACKEND")
        return row

    def catalog(self, org: str, codex_login_owner: str | None, browser: str) -> dict:
        rows = [self._row(org, CODEX, codex_login_owner)]
        if self.owns_gemini(browser):
            rows.append(self._row(org, GEMINI, self.login_owner))
        else:
            rows.append({"provider": GEMINI, "installed": True, "signed_in": False, "models": [],
                         "login_pending": False, "refusal": "REFUSE_GEMINI_SESSION"})
        # These are options for a manual handoff. Studio does not verify
        # the user's model, installation, or sign-in in Claude.
        models = self.catalogs.setdefault((org, CLAUDE), {})
        if not models:
            models.update((model, ModelChoice(CLAUDE, model, "interactive")) for model in MODELS)
        rows.append({"provider": CLAUDE, "installed": False, "signed_in": False,
                     "login_pending": False, "handoff": True, "refusal": None,
                     "models": [{**item.selection, "verified": False} for item in models.values()]})
        rows.append(self._row(org, CLAUDE_CLI, None))
        try:
            default = studio_preferences.read_default(self.repo, org)
        except (OSError, ValueError):
            return {"providers": rows, "default": None, "preference_error": "REFUSE_PREFERENCES"}
        if default and default["provider"] == GEMINI and not self.owns_gemini(browser):
            default = None
        return {"providers": rows, "default": default}

    def resolve(self, org: str, selection: dict) -> ModelChoice:
        if selection.keys() != SELECTION or not all(isinstance(value, str) for value in selection.values()):
            raise ValueError("REFUSE_REQUEST")
        provider = selection["provider"]
        item = self.catalogs.get((org, provider), {}).get(selection["model"])
        if item is None or item.selection != selection:
            raise ValueError("REFUSE_MODEL_CHANGED")
        if provider == GEMINI and self.login_owner:
            raise ValueError("REFUSE_LOGIN_PENDING")
        return item

    def _ready(self, org: str, item: ModelChoice) -> GenerationProvider:
        client = self._client(org, item.provider)
        status = client.status()
        if status["refusal"] or not status["states"]["signed_in"]:
            raise ValueError(status["refusal"] or "REFUSE_SIGNED_OUT")
        if item.revision != client.revision:
            raise ValueError("REFUSE_ACCOUNT_CHANGED")
        if item.model not in status["available_models"]:
            raise ValueError("REFUSE_MODEL_CHANGED")
        if isinstance(client, CodexGeneration) and client.tested_model != item.model:
            item.invalidate()
        return client

    def save_default(self, org: str, selection: dict) -> dict:
        item = self.resolve(org, selection) if selection else None
        if item and item.provider != CLAUDE:
            self._ready(org, item)
        try:
            studio_preferences.save_default(self.repo, org, item.source if item else None)
        except (ValueError, OSError):
            raise ValueError("REFUSE_PREFERENCES") from None
        return {}

    @staticmethod
    def _probe(client: GenerationProvider, item: ModelChoice) -> dict:
        item.invalidate()
        probe = client.probe(model=item.model, expected_revision=item.revision, timeout_seconds=30)
        if client.revision != item.revision:
            raise ValueError("REFUSE_ACCOUNT_CHANGED")
        item.verified = True
        return probe

    def test(self, org: str, selection: dict) -> dict:
        item = self.resolve(org, selection)
        probe = self._probe(self._ready(org, item), item)
        return {"probe": {"usage": probe.get("usage", {"status": "unavailable"})}}

    def run_turn(self, org: str, item: ModelChoice, **turn) -> dict:
        try:
            client = self._ready(org, item)
            # Codex also requires its own isolated thread and account probe.
            if isinstance(client, CodexGeneration) and not item.verified:
                self._probe(client, item)
            check_schema(client, item, turn["output_schema"])
            item.verified = True
            return client.run_turn(model=item.model, expected_revision=item.revision, **turn)
        except ValueError as exc:
            if str(exc) in {"REFUSE_ACCOUNT_CHANGED", "REFUSE_AUTH_EXPIRED", "REFUSE_AUTH_POLICY",
                            "REFUSE_SIGNED_OUT", "REFUSE_MODEL", "REFUSE_MODEL_CHANGED", "REFUSE_TOOL_ISOLATION",
                            "REFUSE_MANAGED_SETTINGS"}:
                item.invalidate()
            raise
