"""A Codex connection for Studio generation, independent of workflow dispatch."""

from __future__ import annotations

from ..codex_provider import CodexProvider


class CodexGeneration:
    def __init__(self, client: CodexProvider):
        self.client = client
        self.tested_model: str | None = None

    @property
    def revision(self) -> str:
        return self.client.revision

    def close(self) -> None:
        self.client.close()
        self.tested_model = None

    def status(self) -> dict:
        report = self.client.status()
        if not report["states"]["execution_permitted"]:
            self.tested_model = None
        if report["refusal"] == "REFUSE_MODEL":
            # An unconfigured execution model is normal in the picker.
            return {**report, "refusal": None}
        return report

    def _check(self, revision: str) -> None:
        if not revision or self.revision != revision:
            raise ValueError("REFUSE_ACCOUNT_CHANGED")

    def probe(self, *, model: str, expected_revision: str, timeout_seconds: int) -> dict:
        self._check(expected_revision)
        selected = self.client.select_model(model)
        if selected["refusal"]:
            raise ValueError(selected["refusal"])
        self._check(expected_revision)
        self.tested_model = None
        report = self.client.probe(synthetic_input="realityrode-studio-probe", timeout_seconds=timeout_seconds)
        if not report["states"]["execution_permitted"]:
            raise ValueError(report["refusal"] or "REFUSE_PROVIDER")
        self._check(expected_revision)
        self.tested_model = model
        return report["probe"]

    def run_turn(self, *, model: str, expected_revision: str, **turn) -> dict:
        self._check(expected_revision)
        if model != self.tested_model:
            raise ValueError("REFUSE_MODEL_CHANGED")
        return self.client.run_turn(**turn, before_send=lambda: self._check(expected_revision))
