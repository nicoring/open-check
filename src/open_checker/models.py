"""Persistence models.

Definitions (agents, playbooks, rules, facts, dashboards, eval cases) are *files* in the
project's workspace (see :mod:`open_checker.knowledge.store`). The database holds what happens:
runs, findings, conversations, comments, proposals, revisions, snapshots and eval results.
"""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    webhook_token: Mapped[str] = mapped_column(String(64), default=lambda: secrets.token_urlsafe(24))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    connectors: Mapped[list[Connector]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Connector(Base):
    """A data source: an MCP server, a REST API, or the built-in demo source."""

    __tablename__ = "connectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))
    """Identifier used by agents (``name.tool(...)`` in code mode). snake_case."""
    kind: Mapped[str] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    tool_policy: Mapped[dict[str, Any]] = mapped_column(default=dict)
    """Per-tool permission: ``allow`` (default), ``ask`` (a human approves each call) or ``block``."""
    enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    project: Mapped[Project] = relationship(back_populates="connectors")


class Run(Base):
    """One execution of an agent (scheduled, manual, webhook, chained or as an eval case)."""

    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_agent", "project_id", "agent", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    agent: Mapped[str] = mapped_column(String(120))
    """Slug of the agent definition (``agents/<slug>.md``)."""
    agent_name: Mapped[str] = mapped_column(String(200), default="")
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    """manual | schedule | webhook | agent | eval | reflect (the agent reflects on its own work)"""
    input: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="queued")
    """queued | running | waiting (for a human to approve tool calls) | succeeded | failed"""
    model: Mapped[str] = mapped_column(String(200), default="")
    document: Mapped[str | None] = mapped_column(Text, default=None)
    data: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    """Structured output when the agent declares an output schema."""
    panels: Mapped[list[Any]] = mapped_column(default=list)
    """Resolved panels embedded in the document: ``[{spec, frames, error}]``, in document order."""
    usage: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    state: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    """While ``waiting``: what is needed to resume (message history, source calls so far, usage)."""
    parent_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), default=None
    )
    eval_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="CASCADE"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)

    events: Mapped[list[RunEvent]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunEvent.id"
    )


class RunEvent(Base):
    """A step in a run's trace: a tool call, a code execution, a knowledge lookup, a note."""

    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(500))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    duration_ms: Mapped[int | None] = mapped_column(default=None)
    ok: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    run: Mapped[Run] = relationship(back_populates="events")


class Snapshot(Base):
    """Everything an agent read from its sources during a run, so the run can be replayed (evals)."""

    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), default=None)
    taken_on: Mapped[str] = mapped_column(String(10))
    """ISO date the data was recorded; replays run with this as "today"."""
    catalog: Mapped[dict[str, Any]] = mapped_column(default=dict)
    """``{source: {description, tools: [{name, description, parameters}]}}``"""
    calls: Mapped[list[Any]] = mapped_column(default=list)
    """``[{source, tool, args, result}]``"""
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Finding(Base):
    """A trackable item an agent reported, with continuity across runs via its ``key``."""

    __tablename__ = "findings"
    __table_args__ = (Index("ix_findings_agent_key", "project_id", "agent", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    agent: Mapped[str] = mapped_column(String(120))
    key: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(String(16))
    """new | ongoing | resolved"""
    title: Mapped[str] = mapped_column(String(500))
    labels: Mapped[list[Any]] = mapped_column(default=list)
    entity: Mapped[str | None] = mapped_column(String(200), default=None)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    feedback: Mapped[str | None] = mapped_column(String(16), default=None)
    """useful | not_useful"""
    feedback_note: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Comment(Base):
    """Feedback on anything: a run, a passage of its document, a finding, a trace step, a proposal."""

    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(String(16))
    """run | finding | event | proposal | page"""
    target_id: Mapped[str] = mapped_column(String(300))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), default=None)
    agent: Mapped[str | None] = mapped_column(String(120), default=None)
    quote: Mapped[str] = mapped_column(Text, default="")
    """The passage the comment refers to (selected text)."""
    body: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), default="note")
    """question (opens a conversation) | correction (turned into proposals) | note"""
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    agent: Mapped[str] = mapped_column(String(120))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), default=None)
    finding_key: Mapped[str | None] = mapped_column(String(200), default=None)
    title: Mapped[str] = mapped_column(String(300), default="New conversation")
    history: Mapped[list[Any]] = mapped_column(default=list)
    """pydantic-ai message history (JSON), so follow-ups keep full context."""
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="ChatMessage.id"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(16), default="done")
    """pending | done | error"""
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Proposal(Base):
    """A change to a workspace file suggested by an agent, waiting for review (or auto-applied)."""

    __tablename__ = "proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(300))
    mode: Mapped[str] = mapped_column(String(16), default="append")
    """append (add a note to a page) | replace (new full content) | delete (remove the file)"""
    content: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32))
    """run | reflect | chat | comment | user"""
    source_ref: Mapped[str | None] = mapped_column(String(64), default=None)
    agent: Mapped[str | None] = mapped_column(String(120), default=None)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    """pending | accepted | rejected"""
    resolution: Mapped[str | None] = mapped_column(String(200), default=None)
    """How it was resolved, e.g. 'auto-applied (policy)', 'auto-applied (evals passed)'."""
    eval_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)


class Revision(Base):
    """Every change to a workspace file, by a human or an agent: history and undo."""

    __tablename__ = "revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(300))
    previous: Mapped[str | None] = mapped_column(Text, default=None)
    content: Mapped[str | None] = mapped_column(Text, default=None)
    """``None`` when the file was deleted."""
    author: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, default="")
    proposal_id: Mapped[int | None] = mapped_column(
        ForeignKey("proposals.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class EvalRun(Base):
    """Running a set of eval cases, optionally comparing the current files with a proposal."""

    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    proposal_id: Mapped[int | None] = mapped_column(default=None)
    cases: Mapped[list[Any]] = mapped_column(default=list)
    """Case paths included."""
    status: Mapped[str] = mapped_column(String(16), default="queued")
    """queued | running | done | failed"""
    results: Mapped[list[Any]] = mapped_column(default=list)
    """``[{case, variant: 'current'|'proposed', run_id, passed, checks: [...]}]``"""
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)


class ActionRequest(Base):
    """A tool call an agent wanted to make on a tool whose policy is ``ask``."""

    __tablename__ = "action_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), default=None)
    agent: Mapped[str | None] = mapped_column(String(120), default=None)
    source: Mapped[str] = mapped_column(String(64))
    tool: Mapped[str] = mapped_column(String(200))
    args: Mapped[dict[str, Any]] = mapped_column(default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    tool_call_id: Mapped[str | None] = mapped_column(String(200), default=None)
    """Set when the requesting run is paused on this call: deciding resumes the run."""
    status: Mapped[str] = mapped_column(String(16), default="pending")
    """pending | approved | rejected | failed"""
    note: Mapped[str] = mapped_column(Text, default="")
    """What the human said when deciding (shown to the agent)."""
    result: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    """``{"value": ...}`` or ``{"error": ...}`` once executed."""
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)


class AppSetting(Base):
    """Instance-wide settings edited in the app (model providers and keys, default model)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, default=None)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
