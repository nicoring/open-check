"""Markdown wiki: the shared knowledge base of a project.

Pages are plain markdown files on disk under ``<wiki_root>/<project-slug>/`` so they can be read,
grepped and versioned outside the app. Every change is also logged as a :class:`WikiRevision`
(for review / revert), and agent-originated changes go through :class:`WikiProposal` unless the
project opts into auto-apply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..domain import LearningProposal
from ..models import Project, WikiProposal, WikiRevision

_PAGE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]*(/[a-z0-9][a-z0-9_\-]*)*\.md$")


class InvalidPagePath(ValueError):
    pass


def normalize_page_path(path: str) -> str:
    """Turn user / agent input into a safe relative page path like ``customers/globex.md``."""
    p = path.strip().strip("/").lower()
    if not p.endswith(".md"):
        p += ".md"
    stem = p[:-3]
    parts = [re.sub(r"[^a-z0-9_\-]+", "-", part).strip("-") for part in stem.split("/")]
    parts = [part for part in parts if part]
    if not parts:
        raise InvalidPagePath(f"Invalid page path: {path!r}")
    p = "/".join(parts) + ".md"
    if not _PAGE_RE.match(p):
        raise InvalidPagePath(f"Invalid page path: {path!r}")
    return p


def page_title(path: str, content: str) -> str:
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return Path(path).stem.replace("-", " ").replace("_", " ").capitalize()


@dataclass
class PageInfo:
    path: str
    title: str
    size: int
    updated_at: datetime


@dataclass
class SearchHit:
    path: str
    title: str
    score: int
    snippet: str


class Wiki:
    def __init__(self, root: Path, project: Project) -> None:
        self.project = project
        self.dir = root / project.slug
        self.dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ reading

    def _file(self, path: str) -> Path:
        rel = normalize_page_path(path)
        f = (self.dir / rel).resolve()
        if not f.is_relative_to(self.dir.resolve()):
            raise InvalidPagePath(path)
        return f

    def list_pages(self) -> list[PageInfo]:
        pages = []
        for f in sorted(self.dir.rglob("*.md")):
            rel = f.relative_to(self.dir).as_posix()
            content = f.read_text(encoding="utf-8")
            pages.append(
                PageInfo(
                    path=rel,
                    title=page_title(rel, content),
                    size=len(content),
                    updated_at=datetime.fromtimestamp(f.stat().st_mtime, UTC),
                )
            )
        return pages

    def read(self, path: str) -> str | None:
        f = self._file(path)
        return f.read_text(encoding="utf-8") if f.exists() else None

    def search(self, query: str, limit: int = 8) -> list[SearchHit]:
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 1]
        hits: list[SearchHit] = []
        if not terms:
            return hits
        for info in self.list_pages():
            content = self.read(info.path) or ""
            low = content.lower()
            score = sum(low.count(t) for t in terms) + 5 * sum(
                t in info.path or t in info.title.lower() for t in terms
            )
            if score == 0:
                continue
            first = min((i for t in terms if (i := low.find(t)) >= 0), default=0)
            start = max(0, first - 120)
            snippet = content[start : start + 360].replace("\n", " ")
            hits.append(SearchHit(info.path, info.title, score, snippet))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    def render_for_prompt(self, max_chars: int = 24_000) -> str:
        """The wiki as context for an agent: full text when small, otherwise an index."""
        pages = self.list_pages()
        if not pages:
            return "(The knowledge base is empty.)"
        full = "\n\n".join(f"<page path={p.path!r}>\n{self.read(p.path)}\n</page>" for p in pages)
        if len(full) <= max_chars:
            return full
        index = "\n".join(f"- {p.path}: {p.title} ({p.size} chars)" for p in pages)
        return (
            "The knowledge base is too large to include in full. Page index "
            "(use wiki_read / wiki_search to read pages):\n" + index
        )

    # ------------------------------------------------------------------ writing

    def write(
        self,
        session: Session,
        path: str,
        content: str,
        *,
        author: str,
        reason: str = "",
        proposal_id: int | None = None,
    ) -> WikiRevision:
        f = self._file(path)
        previous = f.read_text(encoding="utf-8") if f.exists() else None
        f.parent.mkdir(parents=True, exist_ok=True)
        if not content.endswith("\n"):
            content += "\n"
        f.write_text(content, encoding="utf-8")
        rev = WikiRevision(
            project_id=self.project.id,
            page=f.relative_to(self.dir).as_posix(),
            previous=previous,
            content=content,
            author=author,
            reason=reason,
            proposal_id=proposal_id,
        )
        session.add(rev)
        session.flush()
        return rev

    def delete(self, session: Session, path: str, *, author: str, reason: str = "") -> None:
        f = self._file(path)
        if not f.exists():
            return
        previous = f.read_text(encoding="utf-8")
        f.unlink()
        session.add(
            WikiRevision(
                project_id=self.project.id,
                page=f.relative_to(self.dir).as_posix(),
                previous=previous,
                content=None,
                author=author,
                reason=reason,
            )
        )

    def revert(self, session: Session, revision: WikiRevision, *, author: str = "user") -> None:
        """Restore the page to the state before ``revision``."""
        if revision.previous is None:
            self.delete(session, revision.page, author=author, reason=f"Revert revision #{revision.id}")
        else:
            self.write(
                session,
                revision.page,
                revision.previous,
                author=author,
                reason=f"Revert revision #{revision.id}",
            )

    # ------------------------------------------------------------------ proposals

    def preview_proposal(self, page: str, title: str, content: str) -> tuple[str | None, str]:
        """Return (current content, content after applying the proposal)."""
        current = self.read(page)
        base = current if current is not None else f"# {title}\n"
        return current, base.rstrip("\n") + "\n\n" + content.strip() + "\n"

    def propose(
        self,
        session: Session,
        learning: LearningProposal,
        *,
        source: str,
        source_ref: str | None = None,
    ) -> WikiProposal:
        """Record a learning. Applied immediately if the project auto-applies learnings."""
        page = normalize_page_path(learning.page)
        proposal = WikiProposal(
            project_id=self.project.id,
            page=page,
            title=learning.title,
            content=learning.content.strip(),
            reason=learning.reason,
            source=source,
            source_ref=source_ref,
        )
        session.add(proposal)
        session.flush()
        if self.project.auto_apply_learnings:
            self.accept(session, proposal)
        return proposal

    def accept(
        self, session: Session, proposal: WikiProposal, *, edited_content: str | None = None
    ) -> WikiRevision:
        if proposal.status != "pending":
            raise ValueError(f"Proposal {proposal.id} is already {proposal.status}")
        if edited_content is not None:
            proposal.content = edited_content.strip()
        _, new = self.preview_proposal(proposal.page, proposal.title, proposal.content)
        rev = self.write(
            session,
            proposal.page,
            new,
            author="agent" if edited_content is None else "user",
            reason=proposal.reason,
            proposal_id=proposal.id,
        )
        proposal.status = "accepted"
        proposal.resolved_at = utcnow()
        return rev

    def reject(self, proposal: WikiProposal) -> None:
        if proposal.status != "pending":
            raise ValueError(f"Proposal {proposal.id} is already {proposal.status}")
        proposal.status = "rejected"
        proposal.resolved_at = utcnow()

    def pending(self, session: Session) -> list[WikiProposal]:
        return list(
            session.scalars(
                select(WikiProposal)
                .where(WikiProposal.project_id == self.project.id, WikiProposal.status == "pending")
                .order_by(WikiProposal.created_at)
            )
        )
