"""Frontmatter schema validation."""
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
    output_contract: Optional[str] = None
    steps: list[str] = Field(default_factory=list)

    @field_validator("effective_to")
    @classmethod
    def validate_dates(cls, v, info):
        if v and info.data.get("effective_from") and v < info.data["effective_from"]:
            raise ValueError("effective_to must be after effective_from")
        return v


def validate_frontmatter(frontmatter: dict) -> KnowledgeDoc:
    """Validate and return KnowledgeDoc from raw frontmatter dict."""
    return KnowledgeDoc(**frontmatter)
