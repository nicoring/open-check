"""Flows, runs (monitoring) and insight feedback."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from ..domain import LearningProposal
from ..models import Flow, InsightRecord, Project, Run, RunEvent, WikiProposal
from ..scheduler import validate_cron
from .schemas import (
    FeedbackIn,
    FlowIn,
    FlowOut,
    FlowPatch,
    FlowSummary,
    InsightOut,
    RunBrief,
    RunDetail,
    RunEventOut,
    RunIn,
)
from .state import (
    SessionDep,
    StateDep,
    flow_out,
    get_or_404,
    latest_run,
    proposal_out,
    run_brief,
    sort_insights,
)

router = APIRouter(prefix="/api")


def _validate_flow(
    s: SessionDep, project_id: int, schedule: str | None, connector_ids: list[int] | None
) -> None:
    if schedule:
        try:
            validate_cron(schedule)
        except ValueError as e:
            raise HTTPException(422, f"Invalid schedule (use 5-field cron, e.g. '0 7 * * 1-5'): {e}") from e
    if connector_ids:
        project = get_or_404(s, Project, project_id)
        valid = {c.id for c in project.connectors}
        unknown = set(connector_ids) - valid
        if unknown:
            raise HTTPException(422, f"Unknown source ids: {sorted(unknown)}")


@router.get("/projects/{project_id}/flows", response_model=list[FlowSummary])
def list_flows(project_id: int, state: StateDep, s: SessionDep) -> list[FlowSummary]:
    get_or_404(s, Project, project_id)
    out = []
    for f in s.scalars(select(Flow).where(Flow.project_id == project_id).order_by(Flow.created_at)):
        last_any = latest_run(s, f.id, kind=None, succeeded=False)
        last_check = latest_run(s, f.id)
        out.append(
            FlowSummary(
                **flow_out(state, f).model_dump(),
                last_run=run_brief(s, last_any, f.name) if last_any else None,
                last_check=run_brief(s, last_check, f.name) if last_check else None,
            )
        )
    return out


@router.post("/projects/{project_id}/flows", response_model=FlowOut, status_code=201)
def create_flow(project_id: int, body: FlowIn, state: StateDep, s: SessionDep) -> FlowOut:
    get_or_404(s, Project, project_id)
    data = body.model_dump()
    data["schedule"] = (data["schedule"] or "").strip() or None
    data["model"] = (data["model"] or "").strip() or None
    _validate_flow(s, project_id, data["schedule"], data["connector_ids"])
    f = Flow(project_id=project_id, **data)
    s.add(f)
    s.flush()
    state.scheduler.sync(f)
    return flow_out(state, f)


@router.get("/flows/{flow_id}", response_model=FlowOut)
def get_flow(flow_id: int, state: StateDep, s: SessionDep) -> FlowOut:
    return flow_out(state, get_or_404(s, Flow, flow_id))


@router.patch("/flows/{flow_id}", response_model=FlowOut)
def patch_flow(flow_id: int, body: FlowPatch, state: StateDep, s: SessionDep) -> FlowOut:
    f = get_or_404(s, Flow, flow_id)
    data = body.model_dump(exclude_unset=True)
    if "schedule" in data:
        data["schedule"] = (data["schedule"] or "").strip() or None
    if "model" in data:
        data["model"] = (data["model"] or "").strip() or None
    _validate_flow(s, f.project_id, data.get("schedule"), data.get("connector_ids"))
    for k, v in data.items():
        setattr(f, k, v)
    s.flush()
    state.scheduler.sync(f)
    return flow_out(state, f)


@router.delete("/flows/{flow_id}", status_code=204)
def delete_flow(flow_id: int, state: StateDep, s: SessionDep) -> None:
    f = get_or_404(s, Flow, flow_id)
    state.scheduler.remove(f.id)
    s.delete(f)


# --------------------------------------------------------------------------- runs


@router.post("/flows/{flow_id}/runs", response_model=RunBrief, status_code=202)
def start_run(flow_id: int, body: RunIn, state: StateDep) -> RunBrief:
    with state.db.session() as s:
        get_or_404(s, Flow, flow_id)
        busy = s.scalars(
            select(Run).where(Run.flow_id == flow_id, Run.status.in_(["queued", "running"]))
        ).first()
        if busy:
            raise HTTPException(409, f"Run #{busy.id} of this flow is still in progress")
    run_id = state.runtime.start_run(flow_id, kind=body.kind, guidance=body.guidance)
    with state.db.session() as s:
        return run_brief(s, get_or_404(s, Run, run_id))


@router.get("/flows/{flow_id}/runs", response_model=list[RunBrief])
def list_flow_runs(flow_id: int, s: SessionDep, limit: int = Query(30, le=200)) -> list[RunBrief]:
    f = get_or_404(s, Flow, flow_id)
    runs = s.scalars(
        select(Run).where(Run.flow_id == flow_id).order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
    )
    return [run_brief(s, r, f.name) for r in runs]


@router.get("/projects/{project_id}/runs", response_model=list[RunBrief])
def list_project_runs(project_id: int, s: SessionDep, limit: int = Query(50, le=500)) -> list[RunBrief]:
    get_or_404(s, Project, project_id)
    runs = s.scalars(
        select(Run)
        .where(Run.project_id == project_id)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(limit)
    )
    return [run_brief(s, r) for r in runs]


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: int, state: StateDep, s: SessionDep) -> RunDetail:
    run = get_or_404(s, Run, run_id)
    brief = run_brief(s, run)
    insights = list(s.scalars(select(InsightRecord).where(InsightRecord.run_id == run.id)))
    events = s.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.id))
    proposals = s.scalars(
        select(WikiProposal)
        .where(
            WikiProposal.project_id == run.project_id,
            WikiProposal.source.in_(["run", "training"]),
            WikiProposal.source_ref == str(run.id),
        )
        .order_by(WikiProposal.id)
    )
    return RunDetail(
        **brief.model_dump(),
        report=run.report,
        training=run.training,
        guidance=run.guidance,
        insights=sort_insights(insights),
        events=[RunEventOut.model_validate(e) for e in events],
        proposals=[proposal_out(state, s, p) for p in proposals],
    )


@router.get("/runs/{run_id}/events", response_model=list[RunEventOut])
def run_events(run_id: int, s: SessionDep, after: int = 0) -> list[RunEventOut]:
    get_or_404(s, Run, run_id)
    events = s.scalars(
        select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > after).order_by(RunEvent.id)
    )
    return [RunEventOut.model_validate(e) for e in events]


# --------------------------------------------------------------------------- insights


@router.get("/flows/{flow_id}/insights/{key}/history", response_model=list[InsightOut])
def insight_history(flow_id: int, key: str, s: SessionDep) -> list[InsightOut]:
    """How one issue evolved across runs (newest first)."""
    items = s.scalars(
        select(InsightRecord)
        .where(InsightRecord.flow_id == flow_id, InsightRecord.key == key)
        .order_by(InsightRecord.created_at.desc())
        .limit(50)
    )
    return [InsightOut.model_validate(i) for i in items]


@router.post("/insights/{insight_id}/feedback", response_model=InsightOut)
def insight_feedback(insight_id: int, body: FeedbackIn, state: StateDep, s: SessionDep) -> InsightOut:
    """Rate an insight. A note can be proposed as knowledge so future runs learn from it."""
    ins = get_or_404(s, InsightRecord, insight_id)
    ins.feedback = body.feedback
    ins.feedback_note = (body.note or "").strip() or None
    if ins.feedback_note and body.remember:
        project = get_or_404(s, Project, ins.project_id)
        entity_slug = ins.key.split(":", 1)[0]
        verdict = (
            "was useful"
            if body.feedback == "useful"
            else "was marked not useful / not actionable"
            if body.feedback == "not_useful"
            else "got a comment"
        )
        state.wiki(project).propose(
            s,
            LearningProposal(
                page=f"feedback/{entity_slug}.md",
                title=f"Feedback: {ins.entity or entity_slug}",
                content=f'- Insight `{ins.key}` ("{ins.title}") {verdict}: {ins.feedback_note}',
                reason="Feedback given on an insight.",
            ),
            source="feedback",
            source_ref=str(ins.id),
        )
    return InsightOut.model_validate(ins)
