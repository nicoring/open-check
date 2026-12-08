"""Domain models shared by the runtime, the API and the agents.

The central idea: a flow run does not produce a fixed dashboard, it produces a :class:`Report` —
a briefing written for a busy reader, made of a headline, prioritized :class:`Insight` items and
a small set of view :class:`Block` s that the agent picks for *this* situation.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class Health(StrEnum):
    good = "good"
    watch = "watch"
    critical = "critical"
    unknown = "unknown"


class Severity(StrEnum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


SEVERITY_RANK: dict[Severity, int] = {
    Severity.info: 0,
    Severity.low: 1,
    Severity.medium: 2,
    Severity.high: 3,
    Severity.critical: 4,
}


class InsightKind(StrEnum):
    risk = "risk"
    opportunity = "opportunity"
    incident = "incident"
    trend = "trend"
    data_quality = "data_quality"


# --------------------------------------------------------------------------- blocks


class KpiItem(BaseModel):
    label: str
    value: str = Field(description="Pre-formatted value, e.g. '1,204' or '98.2%'.")
    delta: str | None = Field(default=None, description="Pre-formatted change, e.g. '-12% vs 7d'.")
    sentiment: Literal["good", "bad", "neutral"] = "neutral"


class KpiBlock(BaseModel):
    type: Literal["kpis"] = "kpis"
    title: str | None = None
    items: list[KpiItem]


class MarkdownBlock(BaseModel):
    type: Literal["markdown"] = "markdown"
    title: str | None = None
    body: str


class TableBlock(BaseModel):
    type: Literal["table"] = "table"
    title: str
    columns: list[str]
    rows: list[list[str | int | float | None]]


class Point(BaseModel):
    t: str = Field(description="X value, usually an ISO date.")
    v: float | None


class Series(BaseModel):
    name: str
    points: list[Point]


class TimeseriesBlock(BaseModel):
    type: Literal["timeseries"] = "timeseries"
    title: str
    unit: str | None = None
    series: list[Series]
    highlight_from: str | None = Field(
        default=None, description="Optional x value from which the interesting period starts."
    )


class EntityStatus(BaseModel):
    entity: str
    health: Health
    note: str = ""


class EntityGridBlock(BaseModel):
    type: Literal["entities"] = "entities"
    title: str
    items: list[EntityStatus]


Block = Annotated[
    KpiBlock | MarkdownBlock | TableBlock | TimeseriesBlock | EntityGridBlock,
    Field(discriminator="type"),
]


# --------------------------------------------------------------------------- insights


class Evidence(BaseModel):
    source: str = Field(description="Connector / system the evidence comes from.")
    detail: str = Field(description="The concrete observation, with numbers.")


class Insight(BaseModel):
    key: str = Field(
        description=(
            "Stable identifier for this issue across runs, e.g. 'globex:usage-drop'. Reuse the key "
            "of a previously reported insight when it is the same underlying issue."
        )
    )
    title: str
    kind: InsightKind = InsightKind.risk
    severity: Severity
    entity: str | None = Field(default=None, description="Customer / service / area concerned.")
    summary: str = Field(description="Two or three sentences: what is going on and why it matters.")
    evidence: list[Evidence] = Field(default_factory=list)
    recommended_action: str | None = None
    confidence: float = Field(default=0.7, ge=0, le=1)


class LearningProposal(BaseModel):
    """Something the agent learned that should be remembered in the project knowledge base."""

    page: str = Field(description="Wiki page path, e.g. 'customers/globex.md' or 'baselines.md'.")
    title: str = Field(description="Page title (used if the page does not exist yet).")
    content: str = Field(description="Markdown to append to the page (a short, self-contained note).")
    reason: str = Field(description="Why this is worth remembering.")


class Report(BaseModel):
    """The output of a flow run — a briefing for someone with two minutes."""

    headline: str = Field(description="One sentence, the single most important takeaway.")
    health: Health
    tldr: list[str] = Field(description="Up to 5 bullet points, most important first.", max_length=8)
    insights: list[Insight] = Field(default_factory=list)
    blocks: list[Block] = Field(
        default_factory=list,
        description="Supporting views chosen for this situation (KPIs, charts, tables, entity grid).",
    )
    all_clear: list[str] = Field(
        default_factory=list, description="What was checked and is fine (short phrases)."
    )
    learnings: list[LearningProposal] = Field(default_factory=list)


class TrainingResult(BaseModel):
    """Output of a training run: knowledge to add to the wiki, plus a summary for the user."""

    summary: str
    learnings: list[LearningProposal]
    open_questions: list[str] = Field(
        default_factory=list, description="Things a human should clarify to improve the flow."
    )


class InsightState(StrEnum):
    new = "new"
    ongoing = "ongoing"
    resolved = "resolved"
