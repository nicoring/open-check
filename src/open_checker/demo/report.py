"""The demo model's internal report structure, and its conversion to the agent output format.

The offline demo model reasons in terms of a fixed briefing (headline, insights, blocks). This
module turns that into what every agent produces: a markdown document with embedded panels, plus
findings.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

import yaml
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


# --------------------------------------------------------------------------- conversion


def _panel(spec: dict[str, Any]) -> str:
    return "```panel\n" + yaml.safe_dump(spec, sort_keys=False, allow_unicode=True).strip() + "\n```"


def block_to_panel(block: Any) -> dict[str, Any] | None:
    if isinstance(block, KpiBlock):
        return {
            "title": block.title or "Key numbers",
            "viz": "stat",
            "width": "full",
            "data": [{i.label: i.value for i in block.items}],
        }
    if isinstance(block, EntityGridBlock):
        return {
            "title": block.title,
            "viz": "status",
            "width": "full",
            "data": [{"name": i.entity, "status": i.health.value, "note": i.note} for i in block.items],
        }
    if isinstance(block, TimeseriesBlock):
        rows: dict[str, dict[str, Any]] = {}
        for s in block.series:
            for p in s.points:
                rows.setdefault(p.t, {"date": p.t})[s.name] = p.v
        options: dict[str, Any] = {}
        if block.unit:
            options["unit"] = block.unit
        if block.highlight_from:
            options["highlight_from"] = block.highlight_from
        return {
            "title": block.title,
            "viz": "timeseries",
            "width": "full",
            "data": list(rows.values()),
            "options": options,
        }
    if isinstance(block, TableBlock):
        return {
            "title": block.title,
            "viz": "table",
            "width": "full",
            "data": [dict(zip(block.columns, r, strict=False)) for r in block.rows],
        }
    if isinstance(block, MarkdownBlock):
        return {"title": block.title or "", "viz": "text", "options": {"content": block.body}}
    return None


def to_output(report: Report) -> dict[str, Any]:
    """Render a report as ``{document, findings}`` (the agent output for agents with findings)."""
    lines = [f"# {report.headline}", ""]
    lines += [f"- {t}" for t in report.tldr]
    for block in report.blocks:
        spec = block_to_panel(block)
        if spec is not None:
            lines += ["", _panel(spec)]
    if report.all_clear:
        lines += ["", "## Checked and fine", ""] + [f"- {a}" for a in report.all_clear]
    findings = [
        {
            "key": i.key,
            "title": i.title,
            "summary": i.summary,
            "labels": [i.severity.value, i.kind.value.replace("_", "-")],
            "entity": i.entity,
            "evidence": [e.model_dump() for e in i.evidence],
            "action": i.recommended_action,
            "confidence": i.confidence,
        }
        for i in report.insights
    ]
    return {"document": "\n".join(lines).strip() + "\n", "findings": findings}
