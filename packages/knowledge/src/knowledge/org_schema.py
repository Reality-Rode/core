"""Validated organization manifests shared by the CLI and runtime."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
import yaml

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def validate_slug(value: str) -> str:
    if not isinstance(value, str) or not _SLUG.fullmatch(value) or value in _DEVICES:
        raise ValueError(f"Invalid organization or document slug: {value!r}")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetRepo(StrictModel):
    path: str = Field(min_length=1)
    default_branch: str = Field(default="main", min_length=1)


class Template(StrictModel):
    id: str
    version: str = Field(min_length=1)
    git_sha: str = Field(min_length=1)
    selected_ids: list[str] = Field(default_factory=list)
    file_hashes: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def slug(cls, value):
        return validate_slug(value)

    @field_validator("selected_ids")
    @classmethod
    def slugs(cls, values):
        return [validate_slug(value) for value in values]


class SharedPolicy(StrictModel):
    id: str
    version: str = Field(min_length=1)
    mode: Literal["mandatory", "optional"]

    @field_validator("id")
    @classmethod
    def slug(cls, value):
        return validate_slug(value)


class GateThresholds(StrictModel):
    tier1_min: float = Field(default=1.0, ge=0, le=1)
    tier2_min: float = Field(default=0.75, ge=0, le=1)


class EvalSettings(StrictModel):
    injection_suite: str = "evals/injection_suite"
    role_evals: str = "evals/roles"
    cases: str = "evals/cases"
    gate_thresholds: GateThresholds = Field(default_factory=GateThresholds)
    holdout_budget: int = Field(default=20, ge=0)

    @field_validator("injection_suite", "role_evals", "cases")
    @classmethod
    def relative_paths(cls, value):
        if not value or PureWindowsPath(value).is_absolute() or PureWindowsPath(value).drive or PurePosixPath(value).is_absolute() or ".." in PureWindowsPath(value).parts or ".." in PurePosixPath(value).parts:
            raise ValueError("Evaluation paths must stay relative to the organization root")
        return value


class Completion(StrictModel):
    changelist: bool = True


def _plain_file(value: str) -> str:
    """Accept one exact file in the project, as Git names it. No folder, pattern or spelling that differs between systems."""
    parts = value.split("/")
    if len(value) > 400 or not value.isprintable() or any(
        not part or part in (".", "..") or part.endswith((" ", ".")) or part.startswith(" ")
        or part.split(".")[0].casefold() in _DEVICES or re.search(r'[<>:"|?*\[\]~\\]', part) for part in parts
    ) or parts[0].casefold() == ".git":
        raise ValueError("Name each tool-written file exactly, relative to the project and with forward slashes")
    return value


class OrgTeam(StrictModel):
    id: str
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    role_ids: list[str]
    workflow_ids: list[str]
    derive_roles: bool = Field(default=False, strict=True)

    @field_validator("id")
    @classmethod
    def slug(cls, value):
        return validate_slug(value)

    @field_validator("role_ids", "workflow_ids")
    @classmethod
    def unique_slugs(cls, values):
        ids = [validate_slug(value) for value in values]
        if len(set(ids)) != len(ids):
            raise ValueError("Team references must be unique")
        return ids


class TeamDirectory(StrictModel):
    teams: list[OrgTeam] = Field(default_factory=list)

    @field_validator("teams")
    @classmethod
    def unique_teams(cls, teams):
        if len({team.id for team in teams}) != len(teams):
            raise ValueError("Team IDs must be unique")
        return teams


class OrgManifest(TeamDirectory):
    schema_version: Literal[1] = 1
    id: str
    name: str = Field(min_length=1)
    description: str = ""
    owner: str = ""
    created_at: datetime | None = None
    status: Literal["active", "inactive", "archived"] = "active"
    target_repo: TargetRepo | None = None
    default_workflow: str | None = "feature-delivery"
    active_roles: list[str] = Field(default_factory=list)
    template: Template | None = None
    excluded_ids: list[str] = Field(default_factory=list)
    shared_policies: list[SharedPolicy] = Field(default_factory=list)
    evals: EvalSettings = Field(default_factory=EvalSettings)
    completion: Completion = Field(default_factory=Completion)
    # Files that the project's tools write by themselves. A change to one is recorded but does not fail a session.
    tool_written_files: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("tool_written_files")
    @classmethod
    def exact_files(cls, values):
        if len({value.casefold() for value in values}) != len(values):
            raise ValueError("Tool-written files must be unique")
        return [_plain_file(value) for value in values]

    @field_validator("id")
    @classmethod
    def slug(cls, value):
        return validate_slug(value)

    @field_validator("default_workflow")
    @classmethod
    def workflow_slug(cls, value):
        return None if value is None else validate_slug(value)

    @field_validator("active_roles", "excluded_ids")
    @classmethod
    def slugs(cls, values):
        return [validate_slug(value) for value in values]

    @model_validator(mode="after")
    def no_role_exclusion_overlap(self):
        if set(self.active_roles) & set(self.excluded_ids):
            raise ValueError("Active roles cannot also be excluded")
        return self


def load_manifest(path: Path) -> OrgManifest:
    with Path(path).open(encoding="utf-8-sig") as stream:
        data = yaml.safe_load(stream)
    if not isinstance(data, dict):
        raise ValueError(f"Organization manifest must be a mapping: {path}")
    return OrgManifest.model_validate(data)
