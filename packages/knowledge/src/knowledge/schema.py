"""Frontmatter schema validation."""
import re
from datetime import date
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from .provider_preferences import normalize as normalize_provider_preferences

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_NonEmptyString = Annotated[str, Field(min_length=1)]


class WorkflowWorker(BaseModel):
    """Worker entry in a managed workflow step."""

    model_config = ConfigDict(strict=True)

    id: str = Field(pattern=r"\S")
    assigned_paths: list[_NonEmptyString] = Field(default_factory=list)


class WorkflowStep(BaseModel):
    """Structured step in a managed workflow document."""

    model_config = ConfigDict(strict=True)

    step_id: str = Field(pattern=r"\S")
    role_id: str = Field(pattern=_SLUG_RE.pattern)
    required_policy_ids: list[_NonEmptyString]
    exclusive_paths: list[_NonEmptyString]
    output_contract: str = Field(pattern=r"\S")
    required_checks: list[_NonEmptyString]
    attempt_limit: int = Field(ge=1)
    workers: list[WorkflowWorker] | None = Field(default=None, min_length=1)


class WatchdogConfig(BaseModel):
    """Validated workflow watchdog configuration."""

    model_config = ConfigDict(extra="forbid", strict=True)

    role: str = Field(..., min_length=1)
    cadence_turns: int = Field(default=5, ge=5, le=10)
    token_warn: int = Field(default=100_000, gt=0)
    token_limit: int = Field(default=150_000, gt=0)

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        if not _SLUG_RE.match(v):
            raise ValueError("watchdog role must be a non-empty slug string")
        return v

    @model_validator(mode="after")
    def validate_thresholds(self) -> "WatchdogConfig":
        if self.token_limit < self.token_warn:
            raise ValueError("watchdog token_limit must be >= token_warn")
        return self


class KnowledgeDoc(BaseModel):
    """Validated knowledge document frontmatter."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., min_length=1)
    type: Literal["policy", "fact", "procedure", "glossary", "decision", "role", "workflow"]
    source: str
    owner: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    effective_from: date
    effective_to: Optional[date] = None
    supersedes: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    injection_tags: list[str] = Field(default_factory=list)
    title: str | None = None
    description: str | None = None

    required_ids: list[str] = Field(default_factory=list)
    allowed_tags: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    model_hint: Optional[str] = None
    model_hints: dict[str, str] = Field(default_factory=dict)
    provider_preferences: list[dict[str, Any]] = Field(default_factory=list)
    watchdog: Optional[WatchdogConfig] = None
    output_contract: Optional[str] = None
    schema_version: StrictInt | None = None
    steps: list[str] | list[WorkflowStep] = Field(default_factory=list)
    on_complete: Optional[dict[str, Any]] = None
    rework_roles: Optional[list[str]] = None
    rework_target: Optional[str] = None
    routing_keywords: Optional[list[str]] = None

    @field_validator("model_hints", mode="before")
    @classmethod
    def normalize_model_hints(cls, v):
        if isinstance(v, dict):
            return {(k.strip().lower() if isinstance(k, str) else k): val for k, val in v.items()}
        return v

    @field_validator("provider_preferences", mode="before")
    @classmethod
    def check_provider_preferences(cls, v):
        return normalize_provider_preferences(v)

    @field_validator("effective_to")
    @classmethod
    def validate_dates(cls, v, info):
        if v and info.data.get("effective_from") and v < info.data["effective_from"]:
            raise ValueError("effective_to must be after effective_from")
        return v

    @model_validator(mode="after")
    def validate_workflow_fields(self) -> "KnowledgeDoc":
        if self.provider_preferences and self.type != "role":
            raise ValueError("Only a role can have provider_preferences")
        if self.type == "workflow" and self.schema_version is not None:
            if self.schema_version != 2:
                raise ValueError("unsupported workflow schema version")
            if not self.steps or any(not isinstance(step, WorkflowStep) for step in self.steps):
                raise ValueError("v2 workflows require a non-empty list of structured steps")
            step_ids = {step.step_id for step in self.steps}
            if len(step_ids) != len(self.steps):
                raise ValueError("step_id values must be unique")
            role_ids = [step.role_id for step in self.steps]
        else:
            for step in self.steps:
                if not isinstance(step, str) or not _SLUG_RE.fullmatch(step):
                    raise ValueError(f"steps entries must be non-empty slug strings, got {step!r}")
            role_ids = self.steps
        if self.rework_target is not None:
            if not isinstance(self.rework_target, str) or not _SLUG_RE.match(self.rework_target):
                raise ValueError(f"rework_target must be a non-empty slug string, got {self.rework_target!r}")
            if role_ids and self.rework_target not in role_ids:
                raise ValueError(
                    f"rework_target {self.rework_target!r} must be listed in steps {role_ids!r}"
                )
        return self


def validate_frontmatter(frontmatter: dict) -> KnowledgeDoc:
    """Validate and return KnowledgeDoc from raw frontmatter dict."""
    return KnowledgeDoc(**frontmatter)
