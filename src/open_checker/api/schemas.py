"""API request / response models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SystemOut(BaseModel):
    default_model: str
    demo_mode: bool
    scheduler_enabled: bool
    model_suggestions: list[str]


# --------------------------------------------------------------------------- projects


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None


class ProjectOut(ORM):
    id: int
    slug: str
    name: str
    description: str
    webhook_token: str
    created_at: datetime


class ProjectSummary(ProjectOut):
    agent_count: int
    connector_count: int
    pending_reviews: int
    open_findings: int
    last_run_at: datetime | None


# --------------------------------------------------------------------------- connectors


class ConnectorIn(BaseModel):
    name: str = Field(description="snake_case identifier the agents use, e.g. 'warehouse'")
    kind: Literal["mcp", "http", "demo"]
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    tool_policy: dict[str, Literal["allow", "ask", "block"]] = Field(default_factory=dict)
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
    tool_policy: dict[str, Literal["allow", "ask", "block"]] | None = None
    enabled: bool | None = None


class ConnectorOut(ORM):
    id: int
    project_id: int
    name: str
    kind: str
    description: str
    config: dict[str, Any]
    tool_policy: dict[str, Any]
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


class SourceCatalog(BaseModel):
    name: str
    description: str
    tools: list[ToolOut]
    error: str | None = None


# --------------------------------------------------------------------------- files


class FileOut(BaseModel):
    path: str
    kind: str
    title: str
    summary: str
    size: int
    updated_at: datetime
    error: str | None = None


class FileContent(FileOut):
    content: str


class FileWrite(BaseModel):
    content: str
    reason: str = ""


class FileProposalIn(BaseModel):
    content: str
    mode: Literal["append", "replace"] = "replace"
    reason: str = ""


class RevisionOut(ORM):
    id: int
    path: str
    previous: str | None
    content: str | None
    author: str
    reason: str
    proposal_id: int | None
    created_at: datetime


class ProposalOut(ORM):
    id: int
    path: str
    kind: str = ""
    mode: str
    content: str
    reason: str
    source: str
    source_ref: str | None
    agent: str | None
    status: str
    resolution: str | None
    eval_run_id: int | None
    created_at: datetime
    resolved_at: datetime | None
    current: str | None = None
    after: str | None = None
    eval: EvalRunOut | None = None


class AcceptIn(BaseModel):
    content: str | None = None
    """Edited content to apply instead of the proposed one."""


# --------------------------------------------------------------------------- agents & runs


class AgentOut(BaseModel):
    slug: str
    path: str
    name: str
    description: str
    preset: str | None
    sources: list[str]
    skills: list[str]
    tools: list[str]
    model: str | None
    effective_model: str
    triggers: list[dict[str, Any]]
    output: dict[str, Any]
    limits: dict[str, Any]
    policy: dict[str, str]
    learning: dict[str, Any]
    enabled: bool
    goal: str
    approach: str
    instructions: str
    next_run_at: datetime | None = None
    next_reflection_at: datetime | None = None
    last_run: RunBrief | None = None
    last_reflection: RunBrief | None = None
    eval_cases: int = 0


class AgentListOut(BaseModel):
    agents: list[AgentOut]
    invalid: dict[str, str]


class PresetOut(BaseModel):
    key: str
    label: str
    description: str


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    preset: str = "blank"
    description: str = ""


class RunIn(BaseModel):
    input: str = ""


class RunBrief(ORM):
    id: int
    project_id: int
    agent: str
    agent_name: str
    trigger: str
    status: str
    model: str
    input: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    usage: dict[str, Any]
    parent_run_id: int | None
    eval_run_id: int | None
    summary: str | None = None
    open_findings: int = 0
    labels: dict[str, int] = Field(default_factory=dict)


class RunEventOut(ORM):
    id: int
    type: str
    title: str
    data: dict[str, Any]
    duration_ms: int | None
    ok: bool
    created_at: datetime


class FindingOut(ORM):
    id: int
    run_id: int
    agent: str
    key: str
    position: int
    state: str
    title: str
    labels: list[str]
    entity: str | None
    data: dict[str, Any]
    first_seen_at: datetime
    feedback: str | None
    feedback_note: str | None
    created_at: datetime


class CommentOut(ORM):
    id: int
    target_type: str
    target_id: str
    run_id: int | None
    agent: str | None
    quote: str
    body: str
    kind: str
    conversation_id: int | None
    created_at: datetime


class ActionOut(ORM):
    id: int
    run_id: int | None
    agent: str | None
    source: str
    tool: str
    args: dict[str, Any]
    reason: str
    tool_call_id: str | None
    """Set when the run is paused on this call and resumes once it is decided."""
    status: str
    note: str
    result: dict[str, Any] | None
    created_at: datetime
    resolved_at: datetime | None


class ActionDecision(BaseModel):
    note: str = ""


class ApproachChange(BaseModel):
    revision_id: int
    created_at: datetime
    author: str
    reason: str
    proposal_id: int | None
    before: str
    after: str


class LearningOut(BaseModel):
    approach_history: list[ApproachChange]
    reflections: list[RunBrief]
    pending: list[ProposalOut]


class RunDetail(RunBrief):
    document: str | None
    data: dict[str, Any] | None
    panels: list[Any]
    events: list[RunEventOut]
    findings: list[FindingOut]
    comments: list[CommentOut]
    proposals: list[ProposalOut]
    actions: list[ActionOut]
    snapshot_id: int | None = None
    children: list[RunBrief] = Field(default_factory=list)


class FeedbackIn(BaseModel):
    verdict: Literal["useful", "not_useful"] | None
    note: str | None = None


class CommentIn(BaseModel):
    target_type: Literal["run", "finding", "event", "proposal", "page"]
    target_id: str
    body: str = Field(min_length=1)
    kind: Literal["question", "correction", "note"] = "note"
    quote: str = ""
    run_id: int | None = None


class HomeAgent(BaseModel):
    agent: AgentOut
    run: RunDetail | None


class HomeOut(BaseModel):
    project: ProjectOut
    agents: list[HomeAgent]
    findings: list[FindingOut]
    pending_reviews: int
    pending_actions: int
    running: list[RunBrief]


# --------------------------------------------------------------------------- dashboards & queries


class DashboardOut(BaseModel):
    slug: str
    path: str
    title: str
    description: str
    variables: list[dict[str, Any]]
    panels: list[dict[str, Any]]


class DashboardRender(BaseModel):
    dashboard: DashboardOut
    variables: list[dict[str, Any]]
    panels: list[dict[str, Any]]


class QueryIn(BaseModel):
    query: dict[str, Any]
    variables: dict[str, Any] = Field(default_factory=dict)


class QueryOut(BaseModel):
    frames: list[dict[str, Any]]
    error: str | None = None


# --------------------------------------------------------------------------- evals


class EvalCaseOut(BaseModel):
    path: str
    agent: str
    title: str
    description: str
    input: str
    snapshot: int | None
    expect: list[dict[str, Any]]
    last: dict[str, Any] | None = None


class EvalListOut(BaseModel):
    cases: list[EvalCaseOut]
    invalid: dict[str, str]


class EvalStart(BaseModel):
    cases: list[str] | None = None
    agent: str | None = None


class EvalRunOut(ORM):
    id: int
    proposal_id: int | None
    cases: list[str]
    status: str
    results: list[Any]
    summary: dict[str, Any]
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class CaseFromRun(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    expect: list[dict[str, Any]] = Field(min_length=1)
    input: str | None = None


class SnapshotOut(ORM):
    id: int
    run_id: int | None
    taken_on: str
    created_at: datetime
    sources: list[str] = Field(default_factory=list)
    calls: int = 0


# --------------------------------------------------------------------------- conversations


class ChatMessageOut(ORM):
    id: int
    role: str
    content: str
    steps: list[Any]
    status: str
    created_at: datetime


class ConversationOut(ORM):
    id: int
    project_id: int
    agent: str
    run_id: int | None
    finding_key: str | None
    title: str
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[ChatMessageOut]
    proposals: list[ProposalOut] = Field(default_factory=list)


class ConversationIn(BaseModel):
    agent: str | None = None
    run_id: int | None = None
    finding_key: str | None = None
    title: str | None = None
    message: str | None = None


class MessageIn(BaseModel):
    content: str = Field(min_length=1)


ProposalOut.model_rebuild()
AgentOut.model_rebuild()
