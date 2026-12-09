"""System info, projects and their home view, sources (connectors) and webhooks."""

from __future__ import annotations

import json
import re
import shutil
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select

from ..config import DEMO_MODEL
from ..connectors.registry import ConnectorSet, build_connector
from ..demo.seed import seed_demo
from ..models import ActionRequest, Connector, Finding, Project, Proposal, Run
from ..presets import default_files
from ..runtime.runner import AgentNotFound
from .routes_agents import run_detail
from .schemas import (
    ConnectorIn,
    ConnectorOut,
    ConnectorPatch,
    ConnectorTestOut,
    FindingOut,
    HomeAgent,
    HomeOut,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    ProjectSummary,
    SourceCatalog,
    SystemOut,
    ToolOut,
)
from .state import SessionDep, StateDep, agent_out, finding_rank, get_or_404, latest_run, run_brief

router = APIRouter(prefix="/api")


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
def list_projects(state: StateDep, s: SessionDep) -> list[ProjectSummary]:
    out = []
    for p in s.scalars(select(Project).order_by(Project.created_at)):
        agents, _ = state.store(p).agents()
        last = s.scalar(select(func.max(Run.created_at)).where(Run.project_id == p.id, Run.trigger != "eval"))
        out.append(
            ProjectSummary(
                **ProjectOut.model_validate(p).model_dump(),
                agent_count=len(agents),
                connector_count=s.scalar(
                    select(func.count()).select_from(Connector).where(Connector.project_id == p.id)
                )
                or 0,
                pending_reviews=s.scalar(
                    select(func.count())
                    .select_from(Proposal)
                    .where(Proposal.project_id == p.id, Proposal.status == "pending")
                )
                or 0,
                open_findings=len(_open_findings(state, s, p)),
                last_run_at=last,
            )
        )
    return out


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, state: StateDep, s: SessionDep) -> Project:
    base = _slugify(body.name)
    slug, n = base, 2
    while s.scalars(select(Project).where(Project.slug == slug)).first():
        slug, n = f"{base}-{n}", n + 1
    p = Project(slug=slug, name=body.name, description=body.description)
    s.add(p)
    s.flush()
    store = state.store(p)
    for path, content in default_files().items():
        if store.read(path) is None:
            store.write(s, path, content, author="system", reason="Project defaults")
    return p


@router.post("/demo", response_model=ProjectOut, status_code=201)
def create_demo(state: StateDep, s: SessionDep) -> Project:
    project = seed_demo(s, state.settings.workspace_root)
    s.flush()
    state.scheduler.sync_project(project.id)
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
    workspace = state.store(p).dir
    s.delete(p)
    s.flush()
    shutil.rmtree(workspace, ignore_errors=True)
    state.scheduler.sync_project(project_id)


def _open_findings(state: StateDep, s: SessionDep, p: Project) -> list[Finding]:
    agents, _ = state.store(p).agents()
    out: list[Finding] = []
    for a in agents:
        last = latest_run(s, p.id, a.slug)
        if last is not None:
            out += s.scalars(
                select(Finding).where(Finding.run_id == last.id, Finding.state != "resolved")
            ).all()
    return out


@router.get("/projects/{project_id}/home", response_model=HomeOut)
def home(project_id: int, state: StateDep, s: SessionDep) -> HomeOut:
    """The project at a glance: every agent's latest output, and the top findings across agents."""
    p = get_or_404(s, Project, project_id)
    agents, _ = state.store(p).agents()
    items = []
    for a in agents:
        last = latest_run(s, p.id, a.slug)
        items.append(
            HomeAgent(
                agent=agent_out(state, s, p, a),
                run=run_detail(state, s, last, events=False) if last else None,
            )
        )
    findings = sorted(_open_findings(state, s, p), key=finding_rank)
    running = s.scalars(
        select(Run).where(
            Run.project_id == p.id, Run.status.in_(["queued", "running"]), Run.trigger != "eval"
        )
    ).all()
    return HomeOut(
        project=ProjectOut.model_validate(p),
        agents=items,
        findings=[FindingOut.model_validate(f) for f in findings],
        pending_reviews=s.scalar(
            select(func.count())
            .select_from(Proposal)
            .where(Proposal.project_id == p.id, Proposal.status == "pending")
        )
        or 0,
        pending_actions=s.scalar(
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.project_id == p.id, ActionRequest.status == "pending")
        )
        or 0,
        running=[run_brief(s, r) for r in running],
    )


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
    s.delete(get_or_404(s, Connector, connector_id))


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


@router.get("/projects/{project_id}/catalog", response_model=list[SourceCatalog])
async def catalog(project_id: int, state: StateDep) -> list[SourceCatalog]:
    """All enabled sources with their tools (for the query editor)."""
    with state.db.session() as s:
        get_or_404(s, Project, project_id)
        rows = state.runtime.connector_rows(s, project_id)
    out = []
    async with ConnectorSet(rows) as cs:
        for name, oc in sorted(cs.connectors.items()):
            out.append(
                SourceCatalog(
                    name=name,
                    description=oc.connector.description,
                    tools=[
                        ToolOut(name=t.name, description=t.description, parameters=t.parameters)
                        for t in cs.visible_tools(name)
                    ],
                )
            )
        out += [SourceCatalog(name=n, description="", tools=[], error=e) for n, e in cs.errors.items()]
    return out


# --------------------------------------------------------------------------- webhooks


@router.post("/hooks/{project_slug}/{agent_slug}", status_code=202)
async def webhook(
    project_slug: str, agent_slug: str, token: str, request: Request, state: StateDep
) -> dict[str, Any]:
    """Trigger an agent from another system. The request body (JSON or text) becomes the run's input."""
    with state.db.session() as s:
        p = s.scalars(select(Project).where(Project.slug == project_slug)).first()
        if p is None or token != p.webhook_token:
            raise HTTPException(404, "Unknown project or wrong token")
        try:
            agent = state.store(p).agent(agent_slug)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        if not any(t.type == "webhook" for t in agent.triggers):
            raise HTTPException(403, f"Agent {agent_slug!r} has no webhook trigger")
        pid = p.id
    raw = await request.body()
    try:
        payload = json.dumps(json.loads(raw), indent=1) if raw else ""
    except ValueError:
        payload = raw.decode("utf-8", "replace")
    try:
        run_id = state.runtime.start_run(pid, agent_slug, trigger="webhook", input=payload[:50_000])
    except AgentNotFound as e:
        raise HTTPException(404, str(e)) from e
    return {"run_id": run_id}
