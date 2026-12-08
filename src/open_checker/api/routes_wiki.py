"""Knowledge base: pages, history / revert, and the review queue."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from ..knowledge.wiki import InvalidPagePath, normalize_page_path, page_title
from ..models import Project, WikiProposal, WikiRevision
from .schemas import AcceptIn, PageContent, PageIn, PageOut, ProposalOut, RevisionOut
from .state import SessionDep, StateDep, get_or_404, proposal_out

router = APIRouter(prefix="/api")


def _path(path: str) -> str:
    try:
        return normalize_page_path(path)
    except InvalidPagePath as e:
        raise HTTPException(422, str(e)) from e


@router.get("/projects/{project_id}/wiki", response_model=list[PageOut])
def list_pages(project_id: int, state: StateDep, s: SessionDep) -> list[PageOut]:
    wiki = state.wiki(get_or_404(s, Project, project_id))
    return [
        PageOut(path=p.path, title=p.title, size=p.size, updated_at=p.updated_at) for p in wiki.list_pages()
    ]


@router.get("/projects/{project_id}/wiki/page", response_model=PageContent)
def read_page(project_id: int, state: StateDep, s: SessionDep, path: str = Query(...)) -> PageContent:
    wiki = state.wiki(get_or_404(s, Project, project_id))
    p = _path(path)
    content = wiki.read(p)
    if content is None:
        raise HTTPException(404, f"Page {p} not found")
    return PageContent(path=p, title=page_title(p, content), content=content)


@router.put("/projects/{project_id}/wiki/page", response_model=PageContent)
def write_page(project_id: int, body: PageIn, state: StateDep, s: SessionDep) -> PageContent:
    wiki = state.wiki(get_or_404(s, Project, project_id))
    p = _path(body.path)
    if wiki.read(p) == body.content or wiki.read(p) == body.content + "\n":
        return PageContent(path=p, title=page_title(p, body.content), content=body.content)
    wiki.write(s, p, body.content, author="user", reason=body.reason or "Edited by user")
    content = wiki.read(p) or ""
    return PageContent(path=p, title=page_title(p, content), content=content)


@router.delete("/projects/{project_id}/wiki/page", status_code=204)
def delete_page(project_id: int, state: StateDep, s: SessionDep, path: str = Query(...)) -> None:
    wiki = state.wiki(get_or_404(s, Project, project_id))
    wiki.delete(s, _path(path), author="user", reason="Deleted by user")


@router.get("/projects/{project_id}/wiki/history", response_model=list[RevisionOut])
def history(
    project_id: int, s: SessionDep, path: str | None = None, limit: int = Query(100, le=500)
) -> list[WikiRevision]:
    get_or_404(s, Project, project_id)
    q = select(WikiRevision).where(WikiRevision.project_id == project_id)
    if path:
        q = q.where(WikiRevision.page == _path(path))
    return list(s.scalars(q.order_by(WikiRevision.id.desc()).limit(limit)))


@router.post("/wiki/revisions/{revision_id}/revert", response_model=RevisionOut)
def revert(revision_id: int, state: StateDep, s: SessionDep) -> WikiRevision:
    rev = get_or_404(s, WikiRevision, revision_id)
    project = get_or_404(s, Project, rev.project_id)
    state.wiki(project).revert(s, rev)
    s.flush()
    latest = s.scalars(
        select(WikiRevision).where(WikiRevision.project_id == project.id).order_by(WikiRevision.id.desc())
    ).first()
    assert latest is not None
    return latest


@router.get("/projects/{project_id}/wiki/proposals", response_model=list[ProposalOut])
def proposals(project_id: int, state: StateDep, s: SessionDep, status: str = "pending") -> list[ProposalOut]:
    get_or_404(s, Project, project_id)
    q = select(WikiProposal).where(WikiProposal.project_id == project_id)
    if status != "all":
        q = q.where(WikiProposal.status == status)
    items = s.scalars(
        q.order_by(WikiProposal.id.desc() if status != "pending" else WikiProposal.id).limit(200)
    )
    return [proposal_out(state, s, p) for p in items]


@router.post("/wiki/proposals/{proposal_id}/accept", response_model=ProposalOut)
def accept(proposal_id: int, body: AcceptIn, state: StateDep, s: SessionDep) -> ProposalOut:
    p = get_or_404(s, WikiProposal, proposal_id)
    project = get_or_404(s, Project, p.project_id)
    try:
        state.wiki(project).accept(s, p, edited_content=body.content)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return proposal_out(state, s, p)


@router.post("/wiki/proposals/{proposal_id}/reject", response_model=ProposalOut)
def reject(proposal_id: int, state: StateDep, s: SessionDep) -> ProposalOut:
    p = get_or_404(s, WikiProposal, proposal_id)
    project = get_or_404(s, Project, p.project_id)
    try:
        state.wiki(project).reject(p)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return proposal_out(state, s, p)
