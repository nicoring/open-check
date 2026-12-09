"""Agents, their runs and outputs, findings, comments and approval requests."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..knowledge.defs import AGENT_META_KEYS, BODY_KEYS, AgentDef, DefinitionError, parse_agent
from ..knowledge.store import normalize_path
from ..models import ActionRequest, Comment, Finding, Project, Proposal, Revision, Run, RunEvent, Snapshot
from ..presets import PRESETS, agent_file
from ..runtime.runner import AgentNotFound
from ..scheduler import validate_cron
from .schemas import (
    ActionDecision,
    ActionOut,
    AgentCreate,
    AgentListOut,
    AgentOut,
    ApproachChange,
    CommentIn,
    CommentOut,
    FeedbackIn,
    FindingOut,
    LearningOut,
    PresetOut,
    RunBrief,
    RunDetail,
    RunEventOut,
    RunIn,
    SnapshotOut,
)
from .state import (
    AppState,
    SessionDep,
    StateDep,
    agent_out,
    finding_rank,
    get_or_404,
    proposal_out,
    run_brief,
)

router = APIRouter(prefix="/api")


def _agent(state: AppState, project: Project, slug: str) -> AgentDef:
    try:
        return state.store(project).agent(slug)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except DefinitionError as e:
        raise HTTPException(422, f"agents/{slug}.md is invalid: {e}") from e


@router.get("/presets", response_model=list[PresetOut])
def presets() -> list[PresetOut]:
    return [PresetOut(key=p.key, label=p.label, description=p.description) for p in PRESETS.values()]


@router.get("/projects/{project_id}/agents", response_model=AgentListOut)
def list_agents(project_id: int, state: StateDep, s: SessionDep) -> AgentListOut:
    p = get_or_404(s, Project, project_id)
    agents, invalid = state.store(p).agents()
    return AgentListOut(agents=[agent_out(state, s, p, a) for a in agents], invalid=invalid)


@router.post("/projects/{project_id}/agents", response_model=AgentOut, status_code=201)
def create_agent(project_id: int, body: AgentCreate, state: StateDep, s: SessionDep) -> AgentOut:
    p = get_or_404(s, Project, project_id)
    if body.preset not in PRESETS:
        raise HTTPException(422, f"Unknown preset {body.preset!r}")
    store = state.store(p)
    base = normalize_path(f"agents/{body.name}")[len("agents/") : -3]
    slug, n = base, 2
    while store.read(f"agents/{slug}.md") is not None:
        slug, n = f"{base}-{n}", n + 1
    content = agent_file(body.preset, body.name, body.description)
    # chained presets point at an agent that may not exist here: keep only valid references
    agents, _ = store.agents()
    names = {a.slug for a in agents}
    a = AgentDef.model_validate({**_parse(content).model_dump(by_alias=True), "slug": slug})
    a.triggers = [t for t in a.triggers if t.type != "agent" or t.agent in names]
    store.write(
        s, f"agents/{slug}.md", a.to_file(), author="user", reason=f"New agent from preset '{body.preset}'"
    )
    state.scheduler.sync_project(p.id)
    return agent_out(state, s, p, _agent(state, p, slug))


def _parse(content: str) -> AgentDef:
    from ..knowledge.defs import parse_agent

    return parse_agent("agents/new.md", content)


@router.get("/projects/{project_id}/agents/{slug}", response_model=AgentOut)
def get_agent(project_id: int, slug: str, state: StateDep, s: SessionDep) -> AgentOut:
    p = get_or_404(s, Project, project_id)
    return agent_out(state, s, p, _agent(state, p, slug))


@router.put("/projects/{project_id}/agents/{slug}", response_model=AgentOut)
def update_agent(
    project_id: int, slug: str, body: dict[str, Any], state: StateDep, s: SessionDep
) -> AgentOut:
    """Update an agent's configuration (any front matter key) and/or its goal, approach and notes."""
    p = get_or_404(s, Project, project_id)
    current = _agent(state, p, slug)
    unknown = set(body) - AGENT_META_KEYS - set(BODY_KEYS)
    if unknown:
        raise HTTPException(422, f"Unknown fields: {sorted(unknown)}")
    merged = {**current.model_dump(by_alias=True), **body}
    try:
        updated = AgentDef.model_validate(merged)
        for cron in [t.cron for t in updated.triggers] + [updated.learning.reflect]:
            if cron:
                validate_cron(cron)
    except (ValueError, DefinitionError) as e:
        raise HTTPException(422, str(e)) from e
    state.store(p).write(s, current.path, updated.to_file(), author="user", reason="Edited agent settings")
    state.scheduler.sync_project(p.id)
    return agent_out(state, s, p, _agent(state, p, slug))


@router.delete("/projects/{project_id}/agents/{slug}", status_code=204)
def delete_agent(project_id: int, slug: str, state: StateDep, s: SessionDep) -> None:
    p = get_or_404(s, Project, project_id)
    a = _agent(state, p, slug)
    state.store(p).delete(s, a.path, author="user", reason="Deleted agent")
    state.scheduler.sync_project(p.id)


# --------------------------------------------------------------------------- runs


@router.post("/projects/{project_id}/agents/{slug}/runs", response_model=RunBrief, status_code=202)
def start_run(project_id: int, slug: str, body: RunIn, state: StateDep, s: SessionDep) -> RunBrief:
    p = get_or_404(s, Project, project_id)
    _agent(state, p, slug)
    busy = s.scalars(
        select(Run).where(
            Run.project_id == project_id,
            Run.agent == slug,
            Run.status.in_(["queued", "running"]),
            Run.trigger != "eval",
        )
    ).first()
    if busy is not None:
        raise HTTPException(409, f"This agent is already running (run {busy.id}).")
    try:
        run_id = state.runtime.start_run(project_id, slug, trigger="manual", input=body.input)
    except AgentNotFound as e:
        raise HTTPException(404, str(e)) from e
    s.expire_all()
    return run_brief(s, get_or_404(s, Run, run_id))


@router.post("/projects/{project_id}/agents/{slug}/reflect", response_model=RunBrief, status_code=202)
def start_reflection(project_id: int, slug: str, state: StateDep, s: SessionDep) -> RunBrief:
    """Let the agent review its recent work and improve its approach and memory ("dreaming")."""
    p = get_or_404(s, Project, project_id)
    _agent(state, p, slug)
    busy = s.scalars(
        select(Run).where(
            Run.project_id == project_id,
            Run.agent == slug,
            Run.status.in_(["queued", "running"]),
            Run.trigger == "reflect",
        )
    ).first()
    if busy is not None:
        raise HTTPException(409, f"This agent is already reflecting (run {busy.id}).")
    run_id = state.runtime.start_reflection(project_id, slug)
    s.expire_all()
    return run_brief(s, get_or_404(s, Run, run_id))


@router.get("/projects/{project_id}/agents/{slug}/learning", response_model=LearningOut)
def agent_learning(project_id: int, slug: str, state: StateDep, s: SessionDep) -> LearningOut:
    """How the agent's approach evolved, its reflections, and pending changes to its file."""
    p = get_or_404(s, Project, project_id)
    a = _agent(state, p, slug)
    history: list[ApproachChange] = []
    for rev in s.scalars(
        select(Revision)
        .where(Revision.project_id == project_id, Revision.path == a.path)
        .order_by(Revision.created_at.desc(), Revision.id.desc())
        .limit(100)
    ):
        before, after = _approach_of(rev.previous), _approach_of(rev.content)
        if before != after:
            history.append(
                ApproachChange(
                    revision_id=rev.id,
                    created_at=rev.created_at,
                    author=rev.author,
                    reason=rev.reason,
                    proposal_id=rev.proposal_id,
                    before=before,
                    after=after,
                )
            )
    reflections = s.scalars(
        select(Run)
        .where(Run.project_id == project_id, Run.agent == slug, Run.trigger == "reflect")
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(20)
    ).all()
    pending = s.scalars(
        select(Proposal)
        .where(Proposal.project_id == project_id, Proposal.status == "pending", Proposal.agent == slug)
        .order_by(Proposal.created_at.desc())
    ).all()
    return LearningOut(
        approach_history=history,
        reflections=[run_brief(s, r) for r in reflections],
        pending=[proposal_out(state, s, x) for x in pending],
    )


def _approach_of(text: str | None) -> str:
    if not text:
        return ""
    try:
        return parse_agent("agents/x.md", text).approach.strip()
    except DefinitionError:
        return ""


@router.get("/projects/{project_id}/runs", response_model=list[RunBrief])
def list_runs(
    project_id: int, s: SessionDep, agent: str | None = None, include_evals: bool = False, limit: int = 100
) -> list[RunBrief]:
    q = select(Run).where(Run.project_id == project_id)
    if agent:
        q = q.where(Run.agent == agent)
    if not include_evals:
        q = q.where(Run.trigger != "eval")
    runs = s.scalars(q.order_by(Run.created_at.desc(), Run.id.desc()).limit(min(limit, 500))).all()
    return [run_brief(s, r) for r in runs]


def run_detail(state: AppState, s: Session, run: Run, *, events: bool = True) -> RunDetail:
    brief = run_brief(s, run)
    findings = sorted(s.scalars(select(Finding).where(Finding.run_id == run.id)).all(), key=finding_rank)
    snap = s.scalars(select(Snapshot.id).where(Snapshot.run_id == run.id)).first()
    return RunDetail(
        **brief.model_dump(),
        document=run.document,
        data=run.data,
        panels=run.panels,
        events=[RunEventOut.model_validate(e) for e in run.events] if events else [],
        findings=[FindingOut.model_validate(f) for f in findings],
        comments=[
            CommentOut.model_validate(c)
            for c in s.scalars(select(Comment).where(Comment.run_id == run.id).order_by(Comment.created_at))
        ],
        proposals=[
            proposal_out(state, s, p)
            for p in s.scalars(
                select(Proposal).where(
                    Proposal.source.in_(("run", "reflect")), Proposal.source_ref == str(run.id)
                )
            )
        ],
        actions=[
            ActionOut.model_validate(a)
            for a in s.scalars(select(ActionRequest).where(ActionRequest.run_id == run.id))
        ],
        snapshot_id=snap,
        children=[run_brief(s, c) for c in s.scalars(select(Run).where(Run.parent_run_id == run.id))],
    )


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: int, state: StateDep, s: SessionDep) -> RunDetail:
    return run_detail(state, s, get_or_404(s, Run, run_id))


@router.get("/runs/{run_id}/events", response_model=list[RunEventOut])
def run_events(run_id: int, s: SessionDep, after: int = 0) -> list[RunEvent]:
    get_or_404(s, Run, run_id)
    return list(
        s.scalars(
            select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > after).order_by(RunEvent.id)
        )
    )


# --------------------------------------------------------------------------- findings & comments


@router.post("/findings/{finding_id}/feedback", response_model=FindingOut)
def finding_feedback(finding_id: int, body: FeedbackIn, state: StateDep) -> FindingOut:
    """Rate a finding. A note with a 'not useful' verdict becomes a correction the agent turns into knowledge."""
    with state.db.session() as s:  # commit before the correction starts its own transactions
        f = get_or_404(s, Finding, finding_id)
        f.feedback = body.verdict
        f.feedback_note = (body.note or "").strip() or None
        out = FindingOut.model_validate(f)
        project = get_or_404(s, Project, f.project_id)
        s.expunge(project)
    if body.verdict == "not_useful" and out.feedback_note:
        state.runtime.add_comment(
            project,
            target_type="finding",
            target_id=out.key,
            body=out.feedback_note,
            kind="correction",
            quote=f"Finding `{out.key}`: {out.title}",
            run_id=out.run_id,
        )
    return out


@router.get("/projects/{project_id}/findings", response_model=list[FindingOut])
def finding_history(project_id: int, s: SessionDep, key: str, agent: str | None = None) -> list[Finding]:
    q = (
        select(Finding)
        .join(Run, Run.id == Finding.run_id)
        .where(Finding.project_id == project_id, Finding.key == key, Run.trigger != "eval")
    )
    if agent:
        q = q.where(Finding.agent == agent)
    return list(s.scalars(q.order_by(Finding.created_at.desc()).limit(50)))


@router.post("/projects/{project_id}/comments", response_model=CommentOut, status_code=201)
def add_comment(project_id: int, body: CommentIn, state: StateDep) -> CommentOut:
    with state.db.session() as s:
        p = get_or_404(s, Project, project_id)
        s.expunge(p)
    cid = state.runtime.add_comment(
        p,
        target_type=body.target_type,
        target_id=body.target_id,
        body=body.body,
        kind=body.kind,
        quote=body.quote,
        run_id=body.run_id,
    )
    with state.db.session() as s:
        return CommentOut.model_validate(get_or_404(s, Comment, cid))


@router.get("/projects/{project_id}/comments", response_model=list[CommentOut])
def list_comments(project_id: int, s: SessionDep, limit: int = 100) -> list[Comment]:
    return list(
        s.scalars(
            select(Comment)
            .where(Comment.project_id == project_id)
            .order_by(Comment.created_at.desc())
            .limit(limit)
        )
    )


# --------------------------------------------------------------------------- actions & snapshots


@router.get("/projects/{project_id}/actions", response_model=list[ActionOut])
def list_actions(project_id: int, s: SessionDep) -> list[ActionRequest]:
    return list(
        s.scalars(
            select(ActionRequest)
            .where(ActionRequest.project_id == project_id)
            .order_by(ActionRequest.status != "pending", ActionRequest.created_at.desc())
            .limit(200)
        )
    )


async def _decide(state: AppState, action_id: int, approve: bool, body: ActionDecision | None) -> ActionOut:
    with state.db.session() as s:
        get_or_404(s, ActionRequest, action_id)
    try:
        await state.runtime.decide_action(action_id, approve=approve, note=body.note if body else "")
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    with state.db.session() as s:
        return ActionOut.model_validate(get_or_404(s, ActionRequest, action_id))


@router.post("/actions/{action_id}/approve", response_model=ActionOut)
async def approve_action(action_id: int, state: StateDep, body: ActionDecision | None = None) -> ActionOut:
    """Approve a tool call. If its run is paused on it, the run continues with the result."""
    return await _decide(state, action_id, True, body)


@router.post("/actions/{action_id}/reject", response_model=ActionOut)
async def reject_action(action_id: int, state: StateDep, body: ActionDecision | None = None) -> ActionOut:
    """Reject a tool call; a paused run continues and is told (with the note, if any)."""
    return await _decide(state, action_id, False, body)


@router.get("/projects/{project_id}/snapshots", response_model=list[SnapshotOut])
def list_snapshots(project_id: int, s: SessionDep) -> list[SnapshotOut]:
    out = []
    for snap in s.scalars(
        select(Snapshot)
        .where(Snapshot.project_id == project_id)
        .order_by(Snapshot.created_at.desc())
        .limit(100)
    ):
        o = SnapshotOut.model_validate(snap)
        o.sources, o.calls = sorted(snap.catalog), len(snap.calls)
        out.append(o)
    return out
