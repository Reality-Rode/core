"""Pydantic schemas for dashboard data validation."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict


class Metric(BaseModel):
    model_config = ConfigDict(extra="allow")
    value: float
    n: int


class MetricsFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    correlation_scatter: list = []
    generated_at: Optional[str] = None


class AgentRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    last_task: Optional[str] = None
    verified_success_rate: Optional[float] = None
    n: Optional[int] = None


class TraceSpan(BaseModel):
    model_config = ConfigDict(extra="allow")
    event: str
    name: str
    span_id: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None


class TraceRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: Optional[str] = None
    spans: Optional[list[TraceSpan]] = None
    agent_id: Optional[str] = None
    task_id: Optional[str] = None
    passed: Optional[bool] = None
    reason: Optional[str] = None
    source: Optional[Literal["live_session", "injector_eval", "runtime_span"]] = None
    session_id: Optional[str] = None
    turn: Optional[int] = None
    timestamp: Optional[str] = None
    score: Optional[float] = None
    pattern_key: Optional[str] = None


class KnowledgeRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    type: str
    owner: str
    confidence: float
    tags: list
    source: Optional[str] = None
    effective_from: Optional[str] = None
    content: Optional[str] = None


class EvalRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    task_id: str
    agent_id: str
    passed: bool
    score: float
    faults: list
    timestamp: Optional[str] = None


class WorkflowCatalogRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    steps: list[str] = []
    rework_roles: list[str] = []
    rework_target: Optional[str] = None
    on_complete: Optional[dict] = None
    tags: list[str] = []
    owner: Optional[str] = None
