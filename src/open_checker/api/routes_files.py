"""Workspace files (facts, playbooks, rules, agents, dashboards, queries, eval cases), proposals, history."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..knowledge.defs import DefinitionError, kind_of
from ..knowledge.store import InvalidPath, normalize_path
from ..models import Project, Proposal, Revision
from .schemas import AcceptIn, FileContent, FileOut, FileProposalIn, FileWrite, ProposalOut, RevisionOut
from .state import AppState, SessionDep, StateDep, get_or_404, proposal_out

router = APIRouter(prefix="/api")


def _path(path: str) -> str:
    try:
        return normalize_path(path)
    except InvalidPath as e:
        raise HTTPException(422, str(e)) from e


def _after_change(state: AppState, project_id: int, path: str) -> None:
    if kind_of(path) == "agent":
        state.scheduler.sync_project(project_id)


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
def list_files(project_id: int, state: StateDep, s: SessionDep) -> list[FileOut]:
    p = get_or_404(s, Project, project_id)
    return [FileOut(**vars(i)) for i in state.store(p).list_files()]


@router.get("/projects/{project_id}/files/{path:path}", response_model=FileContent)
def read_file(project_id: int, path: str, state: StateDep, s: SessionDep) -> FileContent:
    p = get_or_404(s, Project, project_id)
    store = state.store(p)
    rel = _path(path)
    content = store.read(rel)
    if content is None:
        raise HTTPException(404, f"{rel} does not exist")
    return FileContent(**vars(store.info(rel)), content=content)


@router.put("/projects/{project_id}/files/{path:path}", response_model=FileContent)
def write_file(project_id: int, path: str, body: FileWrite, state: StateDep, s: SessionDep) -> FileContent:
    p = get_or_404(s, Project, project_id)
    store = state.store(p)
    rel = _path(path)
    try:
        store.write(s, rel, body.content, author="user", reason=body.reason or "Edited")
    except DefinitionError as e:
        raise HTTPException(422, f"Not saved — {rel} would be invalid: {e}") from e
    _after_change(state, p.id, rel)
    return FileContent(**vars(store.info(rel)), content=store.read(rel) or "")


@router.delete("/projects/{project_id}/files/{path:path}", status_code=204)
def delete_file(project_id: int, path: str, state: StateDep, s: SessionDep) -> None:
    p = get_or_404(s, Project, project_id)
    rel = _path(path)
    if state.store(p).delete(s, rel, author="user", reason="Deleted") is None:
        raise HTTPException(404, f"{rel} does not exist")
    _after_change(state, p.id, rel)


@router.post("/projects/{project_id}/proposals/{path:path}", response_model=ProposalOut, status_code=201)
def propose_file(
    project_id: int, path: str, body: FileProposalIn, state: StateDep, s: SessionDep
) -> ProposalOut:
    """A human can also propose a change, e.g. to evaluate it against the test cases before applying it."""
    p = get_or_404(s, Project, project_id)
    try:
        proposal = state.store(p).propose(
            s, path=_path(path), content=body.content, mode=body.mode, reason=body.reason, source="user"
        )
    except DefinitionError as e:
        raise HTTPException(422, str(e)) from e
    return proposal_out(state, s, proposal)


@router.get("/projects/{project_id}/history", response_model=list[RevisionOut])
def history(project_id: int, s: SessionDep, path: str | None = None, limit: int = 200) -> list[Revision]:
    q = select(Revision).where(Revision.project_id == project_id)
    if path:
        q = q.where(Revision.path == _path(path))
    return list(s.scalars(q.order_by(Revision.created_at.desc(), Revision.id.desc()).limit(limit)))


@router.post("/revisions/{revision_id}/revert", response_model=RevisionOut)
def revert(revision_id: int, state: StateDep, s: SessionDep) -> Revision:
    rev = get_or_404(s, Revision, revision_id)
    p = get_or_404(s, Project, rev.project_id)
    state.store(p).revert(s, rev)
    _after_change(state, p.id, rev.path)
    latest = s.scalars(
        select(Revision).where(Revision.project_id == p.id).order_by(Revision.id.desc()).limit(1)
    ).first()
    assert latest is not None
    return latest


@router.get("/projects/{project_id}/proposals", response_model=list[ProposalOut])
def list_proposals(
    project_id: int, state: StateDep, s: SessionDep, status: str = "pending", limit: int = 100
) -> list[ProposalOut]:
    q = select(Proposal).where(Proposal.project_id == project_id)
    if status != "all":
        q = q.where(Proposal.status == status)
    q = q.order_by(Proposal.created_at.desc() if status != "pending" else Proposal.created_at).limit(limit)
    return [proposal_out(state, s, p) for p in s.scalars(q)]


@router.post("/proposals/{proposal_id}/accept", response_model=ProposalOut)
def accept(proposal_id: int, body: AcceptIn, state: StateDep, s: SessionDep) -> ProposalOut:
    proposal = get_or_404(s, Proposal, proposal_id)
    p = get_or_404(s, Project, proposal.project_id)
    try:
        state.store(p).accept(s, proposal, edited_content=body.content, resolution="accepted")
    except DefinitionError as e:
        raise HTTPException(422, f"Not applied — the result would be invalid: {e}") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    _after_change(state, p.id, proposal.path)
    return proposal_out(state, s, proposal)


@router.post("/proposals/{proposal_id}/reject", response_model=ProposalOut)
def reject(proposal_id: int, state: StateDep, s: SessionDep) -> ProposalOut:
    proposal = get_or_404(s, Proposal, proposal_id)
    p = get_or_404(s, Project, proposal.project_id)
    try:
        state.store(p).reject(proposal)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return proposal_out(state, s, proposal)
