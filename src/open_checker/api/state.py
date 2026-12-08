"""Shared application state and helpers for route handlers."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Database
from ..knowledge.wiki import Wiki
from ..models import Flow, InsightRecord, Project, Run, WikiProposal
from ..runtime.runner import Runtime
from ..scheduler import FlowScheduler
from .schemas import FlowOut, InsightOut, ProposalOut, RunBrief


@dataclass
class AppState:
    settings: Settings
    db: Database
    runtime: Runtime
    scheduler: FlowScheduler

    def wiki(self, project: Project) -> Wiki:
        return Wiki(self.settings.wiki_root, project)


def get_state(request: Request) -> AppState:
    state: AppState = request.app.state.oc
    return state


def get_session(state: Annotated[AppState, Depends(get_state)]) -> Iterator[Session]:
    with state.db.session() as s:
        yield s


StateDep = Annotated[AppState, Depends(get_state)]
SessionDep = Annotated[Session, Depends(get_session)]


def get_or_404[T](s: Session, model: type[T], id_: int) -> T:
    obj = s.get(model, id_)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {id_} not found")
    return obj


def flow_out(state: AppState, flow: Flow) -> FlowOut:
    out = FlowOut.model_validate(flow)
    out.next_run_at = state.scheduler.next_run(flow.id)
    out.effective_model = state.runtime.model_for(flow)
    return out


def run_brief(s: Session, run: Run, flow_name: str | None = None) -> RunBrief:
    out = RunBrief.model_validate(run)
    if run.report:
        out.headline = run.report.get("headline")
        out.health = run.report.get("health")
    elif run.training:
        out.headline = run.training.get("summary")
    out.insight_count = (
        s.scalar(
            select(func.count())
            .select_from(InsightRecord)
            .where(InsightRecord.run_id == run.id, InsightRecord.state != "resolved")
        )
        or 0
    )
    if flow_name is None:
        flow = s.get(Flow, run.flow_id)
        flow_name = flow.name if flow else ""
    out.flow_name = flow_name
    return out


def proposal_out(state: AppState, s: Session, p: WikiProposal) -> ProposalOut:
    out = ProposalOut.model_validate(p)
    if p.status == "pending":
        project = s.get(Project, p.project_id)
        if project is not None:
            out.current, out.after = state.wiki(project).preview_proposal(p.page, p.title, p.content)
    return out


SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def sort_insights(items: list[InsightRecord]) -> list[InsightOut]:
    items = sorted(items, key=lambda i: (i.state == "resolved", SEVERITY_ORDER.get(i.severity, 9)))
    return [InsightOut.model_validate(i) for i in items]


def latest_run(s: Session, flow_id: int, *, kind: str | None = "check", succeeded: bool = True) -> Run | None:
    q = select(Run).where(Run.flow_id == flow_id)
    if kind:
        q = q.where(Run.kind == kind)
    if succeeded:
        q = q.where(Run.status == "succeeded")
    return s.scalars(q.order_by(Run.created_at.desc(), Run.id.desc()).limit(1)).first()
