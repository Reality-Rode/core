"""Frontmatter schema validation."""
import re
from datetime import date
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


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

    required_ids: list[str] = Field(default_factory=list)
    allowed_tags: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    model_hint: Optional[str] = None
    model_hints: dict[str, str] = Field(default_factory=dict)
    watchdog: Optional[WatchdogConfig] = None
    output_contract: Optional[str] = None
    steps: list[str] = Field(default_factory=list)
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

    @field_validator("effective_to")
    @classmethod
    def validate_dates(cls, v, info):
        if v and info.data.get("effective_from") and v < info.data["effective_from"]:
            raise ValueError("effective_to must be after effective_from")
        return v

    @field_validator("steps")
    @classmethod
    def validate_steps(cls, v: list[str]) -> list[str]:
        for item in v:
            if not isinstance(item, str) or not _SLUG_RE.match(item):
                raise ValueError(f"steps entries must be non-empty slug strings, got {item!r}")
        return v

    @model_validator(mode="after")
    def validate_rework_target(self) -> "KnowledgeDoc":
        if self.rework_target is not None:
            if not isinstance(self.rework_target, str) or not _SLUG_RE.match(self.rework_target):
                raise ValueError(f"rework_target must be a non-empty slug string, got {self.rework_target!r}")
            if self.steps and self.rework_target not in self.steps:
                raise ValueError(
                    f"rework_target {self.rework_target!r} must be listed in steps {self.steps!r}"
                )
        return self


def validate_frontmatter(frontmatter: dict) -> KnowledgeDoc:
    """Validate and return KnowledgeDoc from raw frontmatter dict."""
    return KnowledgeDoc(**frontmatter)
