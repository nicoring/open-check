"""API request / response models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- projects


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    auto_apply_learnings: bool | None = None


class ProjectOut(ORM):
    id: int
    slug: str
    name: str
    description: str
    auto_apply_learnings: bool
    created_at: datetime


class ProjectSummary(ProjectOut):
    flow_count: int
    connector_count: int
    pending_proposals: int
    health: str | None
    headline: str | None
    last_run_at: datetime | None


# --------------------------------------------------------------------------- connectors


class ConnectorIn(BaseModel):
    name: str = Field(description="snake_case identifier the agents use, e.g. 'warehouse'")
    kind: Literal["mcp", "http", "demo"]
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not _IDENT.match(v):
            raise ValueError("Use lowercase letters, digits and underscores, starting with a letter")
        return v


class ConnectorPatch(BaseModel):
    description: str | None = None
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class ConnectorOut(ORM):
    id: int
    project_id: int
    name: str
    kind: str
    description: str
    config: dict[str, Any]
    enabled: bool
    created_at: datetime


class ToolOut(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class ConnectorTestOut(BaseModel):
    ok: bool
    error: str | None = None
    tools: list[ToolOut] = Field(default_factory=list)


# --------------------------------------------------------------------------- flows


class FlowIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    instructions: str = ""
    audience: str = ""
    connector_ids: list[int] = Field(default_factory=list)
    schedule: str | None = None
    model: str | None = None
    code_mode: bool = True
    enabled: bool = True


class FlowPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    instructions: str | None = None
    audience: str | None = None
    connector_ids: list[int] | None = None
    schedule: str | None = None
    model: str | None = None
    code_mode: bool | None = None
    enabled: bool | None = None


class FlowOut(ORM):
    id: int
    project_id: int
    name: str
    description: str
    instructions: str
    audience: str
    connector_ids: list[int]
    schedule: str | None
    model: str | None
    code_mode: bool
    enabled: bool
    created_at: datetime
    next_run_at: datetime | None = None
    effective_model: str = ""


class FlowSummary(FlowOut):
    last_run: RunBrief | None = None
    last_check: RunBrief | None = None


# --------------------------------------------------------------------------- runs


class RunIn(BaseModel):
    kind: Literal["check", "training"] = "check"
    guidance: str = ""


class RunBrief(ORM):
    id: int
    flow_id: int
    project_id: int
    kind: str
    trigger: str
    status: str
    model: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    usage: dict[str, Any]
    headline: str | None = None
    health: str | None = None
    insight_count: int = 0
    flow_name: str = ""


class InsightOut(ORM):
    id: int
    run_id: int
    flow_id: int
    key: str
    state: str
    severity: str
    title: str
    entity: str | None
    data: dict[str, Any]
    first_seen_at: datetime
    created_at: datetime
    feedback: str | None
    feedback_note: str | None


class RunEventOut(ORM):
    id: int
    ts: datetime
    type: str
    title: str
    data: dict[str, Any]
    duration_ms: int | None
    ok: bool


class ProposalOut(ORM):
    id: int
    project_id: int
    page: str
    title: str
    content: str
    reason: str
    source: str
    source_ref: str | None
    status: str
    created_at: datetime
    resolved_at: datetime | None
    current: str | None = None
    after: str | None = None


class RunDetail(RunBrief):
    report: dict[str, Any] | None
    training: dict[str, Any] | None
    guidance: str
    insights: list[InsightOut]
    events: list[RunEventOut]
    proposals: list[ProposalOut]


class FeedbackIn(BaseModel):
    feedback: Literal["useful", "not_useful"] | None
    note: str | None = None
    remember: bool = Field(default=True, description="Also propose the note as knowledge for future runs.")


# --------------------------------------------------------------------------- briefing


class FlowBriefing(BaseModel):
    flow: FlowOut
    run: RunBrief | None
    insights: list[InsightOut]
    running: bool


class Briefing(BaseModel):
    project: ProjectOut
    health: str
    flows: list[FlowBriefing]
    top_insights: list[InsightOut]
    pending_proposals: int


# --------------------------------------------------------------------------- conversations


class ConversationIn(BaseModel):
    flow_id: int | None = None
    run_id: int | None = None
    insight_key: str | None = None
    title: str | None = None
    message: str | None = None


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)


class ChatMessageOut(ORM):
    id: int
    role: str
    content: str
    steps: list[dict[str, Any]]
    status: str
    created_at: datetime


class ConversationOut(ORM):
    id: int
    project_id: int
    flow_id: int | None
    run_id: int | None
    insight_key: str | None
    title: str
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[ChatMessageOut]
    proposals: list[ProposalOut]


# --------------------------------------------------------------------------- wiki


class PageOut(BaseModel):
    path: str
    title: str
    size: int
    updated_at: datetime


class PageContent(BaseModel):
    path: str
    title: str
    content: str


class PageIn(BaseModel):
    path: str
    content: str
    reason: str = ""


class RevisionOut(ORM):
    id: int
    page: str
    previous: str | None
    content: str | None
    author: str
    reason: str
    proposal_id: int | None
    created_at: datetime


class AcceptIn(BaseModel):
    content: str | None = None


class SystemOut(BaseModel):
    default_model: str
    demo_mode: bool
    scheduler_enabled: bool
    model_suggestions: list[str]


FlowSummary.model_rebuild()
