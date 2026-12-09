"""Dashboards and ad-hoc queries (the query editor)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from ..frames import frames_json
from ..knowledge.defs import DashboardDef, DefinitionError, QuerySpec
from ..models import Project
from ..runtime.queries import QueryError
from .schemas import DashboardOut, DashboardRender, QueryIn, QueryOut
from .state import SessionDep, StateDep, get_or_404

router = APIRouter(prefix="/api")


def _out(d: DashboardDef) -> DashboardOut:
    data = d.model_dump(mode="json", exclude_none=True)
    return DashboardOut(
        slug=d.slug,
        path=d.path,
        title=d.title,
        description=d.description,
        variables=data["variables"],
        panels=data["panels"],
    )


@router.get("/projects/{project_id}/dashboards", response_model=list[DashboardOut])
def list_dashboards(project_id: int, state: StateDep, s: SessionDep) -> list[DashboardOut]:
    p = get_or_404(s, Project, project_id)
    dashes, _ = state.store(p).dashboards()
    return [_out(d) for d in dashes]


@router.get("/projects/{project_id}/dashboards/{slug}/render", response_model=DashboardRender)
async def render_dashboard(project_id: int, slug: str, request: Request, state: StateDep) -> DashboardRender:
    """Resolve variables (from the query string, e.g. ``?customer=copperleaf``) and run every panel."""
    with state.db.session() as s:
        p = get_or_404(s, Project, project_id)
        s.expunge(p)
    try:
        dash = state.store(p).dashboard(slug)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except DefinitionError as e:
        raise HTTPException(422, str(e)) from e
    values: dict[str, Any] = dict(request.query_params)
    async with state.runtime.query_context(p) as qc:
        rendered = await qc.dashboard(dash, values)
    return DashboardRender(dashboard=_out(dash), **rendered)


@router.post("/projects/{project_id}/query", response_model=QueryOut)
async def run_query(project_id: int, body: QueryIn, state: StateDep) -> QueryOut:
    with state.db.session() as s:
        p = get_or_404(s, Project, project_id)
        s.expunge(p)
    try:
        spec = QuerySpec.model_validate(body.query)
    except ValidationError as e:
        return QueryOut(frames=[], error=str(e.errors()[0]["msg"]))
    async with state.runtime.query_context(p) as qc:
        try:
            frames = await qc.run(spec, body.variables)
        except QueryError as e:
            return QueryOut(frames=[], error=str(e))
    return QueryOut(frames=frames_json(frames))
