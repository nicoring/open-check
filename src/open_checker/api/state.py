"""Shared application state and helpers for route handlers."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Database
from ..knowledge.defs import AgentDef, kind_of
from ..knowledge.store import Store
from ..models import EvalRun, Finding, Project, Proposal, Run
from ..runtime.runner import Runtime
from ..scheduler import AgentScheduler
from .schemas import AgentOut, EvalRunOut, ProposalOut, RunBrief


@dataclass
class AppState:
    settings: Settings
    db: Database
    runtime: Runtime
    scheduler: AgentScheduler

    def store(self, project: Project) -> Store:
        return self.runtime.store(project)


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


def summary_line(document: str | None) -> str | None:
    """The first meaningful line of a document, for lists."""
    for line in (document or "").splitlines():
        t = line.strip().lstrip("#").strip()
        if t and not t.startswith("```"):
            return t[:300]
    return None


def run_brief(s: Session, run: Run) -> RunBrief:
    out = RunBrief.model_validate(run)
    out.summary = summary_line(run.document) if run.status == "succeeded" else None
    open_f = s.scalars(select(Finding).where(Finding.run_id == run.id, Finding.state != "resolved")).all()
    out.open_findings = len(open_f)
    out.labels = dict(Counter(lbl for f in open_f for lbl in f.labels))
    return out


def latest_run(s: Session, project_id: int, agent: str, *, succeeded: bool = True) -> Run | None:
    q = select(Run).where(
        Run.project_id == project_id, Run.agent == agent, Run.trigger.not_in(("eval", "reflect"))
    )
    if succeeded:
        q = q.where(Run.status == "succeeded")
    return s.scalars(q.order_by(Run.created_at.desc(), Run.id.desc()).limit(1)).first()


def agent_out(
    state: AppState, s: Session, project: Project, a: AgentDef, *, with_last: bool = True
) -> AgentOut:
    data = a.model_dump(mode="json", by_alias=True)
    out = AgentOut(
        **{k: data[k] for k in AgentOut.model_fields if k in data and k not in ("effective_model",)},
        effective_model=state.runtime.model_for(a),
    )
    out.next_run_at = state.scheduler.next_run(project.id, a.slug)
    out.next_reflection_at = state.scheduler.next_run(project.id, a.slug, reflect=True)
    if with_last:
        last = latest_run(s, project.id, a.slug, succeeded=False)
        out.last_run = run_brief(s, last) if last else None
        refl = s.scalars(
            select(Run)
            .where(Run.project_id == project.id, Run.agent == a.slug, Run.trigger == "reflect")
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(1)
        ).first()
        out.last_reflection = run_brief(s, refl) if refl else None
    cases, _ = state.store(project).eval_cases(a.slug)
    out.eval_cases = len(cases)
    return out


def proposal_out(state: AppState, s: Session, p: Proposal) -> ProposalOut:
    out = ProposalOut.model_validate(p)
    out.kind = kind_of(p.path)
    project = s.get(Project, p.project_id)
    if project is not None:
        store = state.store(project)
        if p.status == "pending":
            out.current, out.after = store.apply_change(p.path, p.content, p.mode)
        elif p.mode == "replace":
            out.after = p.content
    if p.eval_run_id is not None:
        ev = s.get(EvalRun, p.eval_run_id)
        out.eval = EvalRunOut.model_validate(ev) if ev else None
    return out


LABEL_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def finding_rank(f: Finding) -> tuple[int, int, int]:
    best = min((LABEL_ORDER.get(lbl, 5) for lbl in f.labels), default=5)
    return (f.state == "resolved", best, f.position)
