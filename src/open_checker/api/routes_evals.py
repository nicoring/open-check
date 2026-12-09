"""Evaluation cases and runs."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from ..models import EvalRun, Project, Proposal
from ..runtime.evals import case_from_run, start_eval
from .schemas import CaseFromRun, EvalCaseOut, EvalListOut, EvalRunOut, EvalStart
from .state import SessionDep, StateDep, get_or_404

router = APIRouter(prefix="/api")


@router.get("/projects/{project_id}/evals", response_model=EvalListOut)
def list_cases(project_id: int, state: StateDep, s: SessionDep, agent: str | None = None) -> EvalListOut:
    p = get_or_404(s, Project, project_id)
    cases, invalid = state.store(p).eval_cases(agent)
    last: dict[str, dict[str, object]] = {}
    for ev in s.scalars(
        select(EvalRun)
        .where(EvalRun.project_id == project_id, EvalRun.status == "done")
        .order_by(EvalRun.created_at.desc())
        .limit(50)
    ):
        for r in ev.results:
            if r.get("variant") == "current" and r["case"] not in last:
                last[r["case"]] = {**r, "eval_run_id": ev.id, "at": ev.created_at.isoformat()}
    return EvalListOut(
        cases=[
            EvalCaseOut(
                path=c.path,
                agent=c.agent,
                title=c.title,
                description=c.description,
                input=c.input,
                snapshot=c.snapshot,
                expect=[e.model_dump(exclude_none=True) for e in c.expect],
                last=last.get(c.path),
            )
            for c in cases
        ],
        invalid=invalid,
    )


@router.post("/projects/{project_id}/evals/run", response_model=EvalRunOut, status_code=202)
def run_evals(project_id: int, body: EvalStart, state: StateDep, s: SessionDep) -> EvalRun:
    p = get_or_404(s, Project, project_id)
    cases = body.cases
    if body.agent:
        agent_cases, _ = state.store(p).eval_cases(body.agent)
        cases = [c.path for c in agent_cases]
    eid = start_eval(state.runtime, project_id, cases=cases)
    s.expire_all()
    return get_or_404(s, EvalRun, eid)


@router.get("/projects/{project_id}/eval-runs", response_model=list[EvalRunOut])
def list_eval_runs(project_id: int, s: SessionDep, limit: int = 30) -> list[EvalRun]:
    return list(
        s.scalars(
            select(EvalRun)
            .where(EvalRun.project_id == project_id)
            .order_by(EvalRun.created_at.desc())
            .limit(limit)
        )
    )


@router.get("/eval-runs/{eval_id}", response_model=EvalRunOut)
def get_eval_run(eval_id: int, s: SessionDep) -> EvalRun:
    return get_or_404(s, EvalRun, eval_id)


@router.post("/proposals/{proposal_id}/evaluate", response_model=EvalRunOut, status_code=202)
def evaluate_proposal(proposal_id: int, state: StateDep, s: SessionDep) -> EvalRun:
    """Run the affected test cases with the current files and with the proposed change."""
    proposal = get_or_404(s, Proposal, proposal_id)
    if proposal.status != "pending":
        raise HTTPException(409, f"Proposal is already {proposal.status}")
    eid = start_eval(state.runtime, proposal.project_id, proposal_id=proposal_id)
    s.expire_all()
    return get_or_404(s, EvalRun, eid)


@router.post("/runs/{run_id}/case", status_code=201)
def save_run_as_case(run_id: int, body: CaseFromRun, state: StateDep, s: SessionDep) -> dict[str, str]:
    """Turn a run into a test case that replays the data it saw."""
    from ..models import Run

    run = get_or_404(s, Run, run_id)
    p = get_or_404(s, Project, run.project_id)
    s.expunge(p)
    try:
        path = case_from_run(state.runtime, p, run_id, title=body.title, expect=body.expect, input=body.input)
    except (ValidationError, ValueError) as e:
        raise HTTPException(422, str(e)) from e
    return {"path": path}
