"""Projects, connectors, the project briefing and system info."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from ..config import DEMO_MODEL
from ..connectors.registry import build_connector
from ..demo.seed import seed_demo
from ..models import Connector, Flow, InsightRecord, Project, Run, WikiProposal
from .schemas import (
    Briefing,
    ConnectorIn,
    ConnectorOut,
    ConnectorPatch,
    ConnectorTestOut,
    FlowBriefing,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    ProjectSummary,
    SystemOut,
    ToolOut,
)
from .state import (
    SessionDep,
    StateDep,
    flow_out,
    get_or_404,
    latest_run,
    run_brief,
    sort_insights,
)

router = APIRouter(prefix="/api")

_HEALTH_RANK = {"critical": 3, "watch": 2, "unknown": 1, "good": 0}


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:60] or "project"


@router.get("/system", response_model=SystemOut)
def system(state: StateDep) -> SystemOut:
    model = state.settings.resolve_default_model()
    return SystemOut(
        default_model=model,
        demo_mode=model == DEMO_MODEL,
        scheduler_enabled=state.settings.scheduler_enabled,
        model_suggestions=[
            "anthropic:claude-opus-5-5",
            "anthropic:claude-sonnet-5-5",
            "anthropic:claude-haiku-5-5",
            "openai:gpt-5",
            "google-gla:gemini-2.5-pro",
            DEMO_MODEL,
        ],
    )


# --------------------------------------------------------------------------- projects


@router.get("/projects", response_model=list[ProjectSummary])
def list_projects(s: SessionDep) -> list[ProjectSummary]:
    out = []
    for p in s.scalars(select(Project).order_by(Project.created_at)):
        healths: list[str] = []
        headline = None
        last_at = None
        for f in p.flows:
            run = latest_run(s, f.id)
            if run and run.report:
                healths.append(run.report.get("health", "unknown"))
                if last_at is None or run.created_at > last_at:
                    last_at, headline = run.created_at, run.report.get("headline")
        pending = s.scalar(
            select(func.count())
            .select_from(WikiProposal)
            .where(WikiProposal.project_id == p.id, WikiProposal.status == "pending")
        )
        out.append(
            ProjectSummary(
                **ProjectOut.model_validate(p).model_dump(),
                flow_count=len(p.flows),
                connector_count=len(p.connectors),
                pending_proposals=pending or 0,
                health=max(healths, key=lambda h: _HEALTH_RANK.get(h, 0)) if healths else None,
                headline=headline,
                last_run_at=last_at,
            )
        )
    return out


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, s: SessionDep) -> Project:
    base = _slugify(body.name)
    slug, n = base, 1
    while s.scalars(select(Project).where(Project.slug == slug)).first():
        n += 1
        slug = f"{base}-{n}"
    p = Project(slug=slug, name=body.name, description=body.description)
    s.add(p)
    s.flush()
    return p


@router.post("/demo", response_model=ProjectOut, status_code=201)
def create_demo(state: StateDep, s: SessionDep) -> Project:
    project = seed_demo(s, state.settings.wiki_root)
    s.flush()
    for f in project.flows:
        state.scheduler.sync(f)
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, s: SessionDep) -> Project:
    return get_or_404(s, Project, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def patch_project(project_id: int, body: ProjectPatch, s: SessionDep) -> Project:
    p = get_or_404(s, Project, project_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    return p


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, state: StateDep, s: SessionDep) -> None:
    p = get_or_404(s, Project, project_id)
    for f in p.flows:
        state.scheduler.remove(f.id)
    s.delete(p)


@router.get("/projects/{project_id}/briefing", response_model=Briefing)
def briefing(project_id: int, state: StateDep, s: SessionDep) -> Briefing:
    """The cross-flow executive briefing: latest result of every flow, most important first."""
    p = get_or_404(s, Project, project_id)
    flows: list[FlowBriefing] = []
    top: list[InsightRecord] = []
    for f in sorted(p.flows, key=lambda f: f.created_at):
        run = latest_run(s, f.id)
        insights: list[InsightRecord] = []
        if run is not None:
            insights = list(s.scalars(select(InsightRecord).where(InsightRecord.run_id == run.id)))
            top += [i for i in insights if i.state != "resolved"]
        running = (
            s.scalars(
                select(Run).where(Run.flow_id == f.id, Run.status.in_(["queued", "running"])).limit(1)
            ).first()
            is not None
        )
        flows.append(
            FlowBriefing(
                flow=flow_out(state, f),
                run=run_brief(s, run, f.name) if run else None,
                insights=sort_insights(insights),
                running=running,
            )
        )
    # the same issue can be reported by several flows: keep the most severe per key
    by_key: dict[str, InsightRecord] = {}
    for i in sort_insights_records(top):
        by_key.setdefault(i.key, i)
    healths = [fb.run.health for fb in flows if fb.run and fb.run.health]
    pending = s.scalar(
        select(func.count())
        .select_from(WikiProposal)
        .where(WikiProposal.project_id == p.id, WikiProposal.status == "pending")
    )
    return Briefing(
        project=ProjectOut.model_validate(p),
        health=max(healths, key=lambda h: _HEALTH_RANK.get(h, 0)) if healths else "unknown",
        flows=flows,
        top_insights=sort_insights(list(by_key.values()))[:8],
        pending_proposals=pending or 0,
    )


def sort_insights_records(items: list[InsightRecord]) -> list[InsightRecord]:
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    return sorted(items, key=lambda i: order.get(i.severity, 9))


# --------------------------------------------------------------------------- connectors


@router.get("/projects/{project_id}/connectors", response_model=list[ConnectorOut])
def list_connectors(project_id: int, s: SessionDep) -> list[Connector]:
    get_or_404(s, Project, project_id)
    return list(s.scalars(select(Connector).where(Connector.project_id == project_id).order_by(Connector.id)))


@router.post("/projects/{project_id}/connectors", response_model=ConnectorOut, status_code=201)
def create_connector(project_id: int, body: ConnectorIn, s: SessionDep) -> Connector:
    get_or_404(s, Project, project_id)
    if s.scalars(
        select(Connector).where(Connector.project_id == project_id, Connector.name == body.name)
    ).first():
        raise HTTPException(409, f"A source named '{body.name}' already exists in this project")
    c = Connector(project_id=project_id, **body.model_dump())
    _check_connector_config(c)
    s.add(c)
    s.flush()
    return c


def _check_connector_config(c: Connector) -> None:
    try:
        build_connector(c)
    except Exception as e:
        raise HTTPException(422, f"Invalid configuration: {e}") from e


@router.patch("/connectors/{connector_id}", response_model=ConnectorOut)
def patch_connector(connector_id: int, body: ConnectorPatch, s: SessionDep) -> Connector:
    c = get_or_404(s, Connector, connector_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    _check_connector_config(c)
    return c


@router.delete("/connectors/{connector_id}", status_code=204)
def delete_connector(connector_id: int, s: SessionDep) -> None:
    c = get_or_404(s, Connector, connector_id)
    for f in s.scalars(select(Flow).where(Flow.project_id == c.project_id)):
        if c.id in (f.connector_ids or []):
            f.connector_ids = [i for i in f.connector_ids if i != c.id]
    s.delete(c)


@router.post("/connectors/{connector_id}/test", response_model=ConnectorTestOut)
async def test_connector(connector_id: int, state: StateDep) -> ConnectorTestOut:
    with state.db.session() as s:
        row = get_or_404(s, Connector, connector_id)
        s.expunge(row)
    try:
        async with build_connector(row) as conn:
            tools = await conn.list_tools()
    except Exception as e:
        return ConnectorTestOut(ok=False, error=str(e))
    return ConnectorTestOut(
        ok=True,
        tools=[ToolOut(name=t.name, description=t.description, parameters=t.parameters) for t in tools],
    )
