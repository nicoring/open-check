"""The project workspace: versioned files that define what agents know and how they behave.

Files live on disk under ``<root>/<project-slug>/`` (readable, greppable, git-able). Every change
is logged as a :class:`Revision` (history and undo). Agent-originated changes are
:class:`Proposal` s, applied according to the proposing agent's policy.

An overlay (``overrides``) lets eval runs see a proposed change without writing it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Project, Proposal, Revision
from .defs import (
    AgentDef,
    DashboardDef,
    DefinitionError,
    EvalCaseDef,
    Kind,
    RuleDef,
    SavedQueryDef,
    kind_of,
    parse_agent,
    parse_dashboard,
    parse_eval,
    parse_query,
    parse_rule,
    split_front_matter,
    summary_of,
    title_of,
    validate_file,
)

_SEGMENT = r"[a-z0-9][a-z0-9_\-]*"
_PATH_RE = re.compile(rf"^{_SEGMENT}(/{_SEGMENT})*\.(md|yaml|yml)$")
EXTENSIONS = (".md", ".yaml", ".yml")


class InvalidPath(ValueError):
    pass


def normalize_path(path: str) -> str:
    """Turn user / agent input into a safe relative path like ``customers/globex.md``."""
    p = path.strip().strip("/").lower()
    ext = next((e for e in EXTENSIONS if p.endswith(e)), None)
    if ext is None:
        ext = ".md"
    else:
        p = p[: -len(ext)]
    parts = [re.sub(r"[^a-z0-9_\-]+", "-", part).strip("-") for part in p.split("/")]
    parts = [part for part in parts if part and part not in (".", "..")]
    if not parts:
        raise InvalidPath(f"Invalid path: {path!r}")
    out = "/".join(parts) + ext
    if not _PATH_RE.match(out):
        raise InvalidPath(f"Invalid path: {path!r}")
    return out


@dataclass
class FileInfo:
    path: str
    kind: Kind
    title: str
    summary: str
    size: int
    updated_at: datetime
    error: str | None = None


@dataclass
class SearchHit:
    path: str
    title: str
    score: int
    snippet: str


@dataclass
class Store:
    root: Path
    project: Project
    overrides: dict[str, str | None] = field(default_factory=dict)
    """path -> content (``None`` = deleted) seen instead of the files on disk (eval candidates)."""

    def __post_init__(self) -> None:
        self.dir = self.root / self.project.slug
        self.dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ reading

    def _file(self, path: str) -> Path:
        rel = normalize_path(path)
        f = (self.dir / rel).resolve()
        if not f.is_relative_to(self.dir.resolve()):
            raise InvalidPath(path)
        return f

    def paths(self) -> list[str]:
        on_disk = {
            f.relative_to(self.dir).as_posix()
            for f in self.dir.rglob("*")
            if f.is_file() and f.suffix in EXTENSIONS and not f.name.startswith(".")
        }
        for p, content in self.overrides.items():
            if content is None:
                on_disk.discard(p)
            else:
                on_disk.add(p)
        return sorted(on_disk)

    def read(self, path: str) -> str | None:
        rel = normalize_path(path)
        if rel in self.overrides:
            return self.overrides[rel]
        f = self._file(rel)
        return f.read_text(encoding="utf-8") if f.exists() else None

    def info(self, path: str) -> FileInfo:
        content = self.read(path) or ""
        kind = kind_of(path)
        error = None
        try:
            validate_file(path, content)
        except DefinitionError as e:
            error = str(e)
        title, summary = path, ""
        if path.endswith(".md"):
            try:
                meta, body = split_front_matter(content)
            except DefinitionError:
                meta, body = {}, content
            title = str(meta.get("name") or title_of(path, body))
            summary = str(meta.get("description") or summary_of(body))
        else:
            m = re.search(r"^title:\s*(.+)$", content, re.M)
            title = m.group(1).strip().strip("\"'") if m else path.rsplit("/", 1)[-1]
            d = re.search(r"^description:\s*(.+)$", content, re.M)
            summary = d.group(1).strip().strip("\"'") if d else ""
        f = self.dir / path
        mtime = datetime.fromtimestamp(f.stat().st_mtime, UTC) if f.exists() else datetime.now(UTC)
        return FileInfo(path, kind, title, summary, len(content), mtime, error)

    def list_files(self, kind: Kind | None = None) -> list[FileInfo]:
        return [self.info(p) for p in self.paths() if kind is None or kind_of(p) == kind]

    def search(self, query: str, limit: int = 8) -> list[SearchHit]:
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 1]
        hits: list[SearchHit] = []
        if not terms:
            return hits
        for path in self.paths():
            content = self.read(path) or ""
            low = content.lower()
            score = sum(low.count(t) for t in terms) + 5 * sum(t in path for t in terms)
            if score == 0:
                continue
            first = min((i for t in terms if (i := low.find(t)) >= 0), default=0)
            start = max(0, first - 120)
            hits.append(
                SearchHit(path, self.info(path).title, score, content[start : start + 360].replace("\n", " "))
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    # ------------------------------------------------------------------ typed loaders

    def agents(self) -> tuple[list[AgentDef], dict[str, str]]:
        """Valid agent definitions, plus ``{path: error}`` for invalid ones."""
        out, errors = [], {}
        for p in self.paths():
            if kind_of(p) == "agent":
                try:
                    out.append(parse_agent(p, self.read(p) or ""))
                except DefinitionError as e:
                    errors[p] = str(e)
        return out, errors

    def agent(self, slug: str) -> AgentDef:
        path = f"agents/{slug}.md"
        text = self.read(path)
        if text is None:
            raise KeyError(f"Agent {slug!r} not found")
        return parse_agent(path, text)

    def rules(self) -> list[RuleDef]:
        out = []
        for p in self.paths():
            if kind_of(p) == "rule":
                try:
                    out.append(parse_rule(p, self.read(p) or ""))
                except DefinitionError:
                    continue
        return out

    def active_rules(self, agent: str, today: date) -> list[RuleDef]:
        return [r for r in self.rules() if r.active(agent, today)]

    def dashboards(self) -> tuple[list[DashboardDef], dict[str, str]]:
        out, errors = [], {}
        for p in self.paths():
            if kind_of(p) == "dashboard":
                try:
                    out.append(parse_dashboard(p, self.read(p) or ""))
                except DefinitionError as e:
                    errors[p] = str(e)
        return out, errors

    def dashboard(self, slug: str) -> DashboardDef:
        for ext in (".yaml", ".yml"):
            text = self.read(f"dashboards/{slug}{ext}")
            if text is not None:
                return parse_dashboard(f"dashboards/{slug}{ext}", text)
        raise KeyError(f"Dashboard {slug!r} not found")

    def saved_query(self, path: str) -> SavedQueryDef:
        rel = normalize_path(path if "/" in path else f"queries/{path}")
        if not rel.endswith((".yaml", ".yml")):
            rel = rel[:-3] + ".yaml"
        text = self.read(rel)
        if text is None:
            raise KeyError(f"Saved query {path!r} not found")
        return parse_query(rel, text)

    def saved_queries(self) -> list[SavedQueryDef]:
        out = []
        for info in self.list_files("query"):
            try:
                out.append(self.saved_query(info.path))
            except (KeyError, DefinitionError):
                continue
        return out

    def eval_cases(self, agent: str | None = None) -> tuple[list[EvalCaseDef], dict[str, str]]:
        out, errors = [], {}
        for p in self.paths():
            if kind_of(p) == "eval" and (agent is None or p.startswith(f"evals/{agent}/")):
                try:
                    out.append(parse_eval(p, self.read(p) or ""))
                except DefinitionError as e:
                    errors[p] = str(e)
        return out, errors

    def render_facts(self, max_chars: int = 24_000) -> str:
        """Facts (the knowledge base proper) as agent context: in full when small, else an index."""
        facts = [p for p in self.paths() if kind_of(p) == "fact"]
        if not facts:
            return "(No facts recorded yet.)"
        full = "\n\n".join(f"<page path={p!r}>\n{self.read(p)}\n</page>" for p in facts)
        if len(full) <= max_chars:
            return full
        return "Too many facts to include in full. Index (use read_page / search_knowledge):\n" + "\n".join(
            f"- {i.path}: {i.title}" for i in (self.info(p) for p in facts)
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
        validate: bool = True,
    ) -> Revision:
        rel = normalize_path(path)
        if not content.endswith("\n"):
            content += "\n"
        if validate:
            validate_file(rel, content)
        f = self._file(rel)
        previous = f.read_text(encoding="utf-8") if f.exists() else None
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")
        rev = Revision(
            project_id=self.project.id,
            path=rel,
            previous=previous,
            content=content,
            author=author,
            reason=reason,
            proposal_id=proposal_id,
        )
        session.add(rev)
        session.flush()
        return rev

    def delete(self, session: Session, path: str, *, author: str, reason: str = "") -> Revision | None:
        rel = normalize_path(path)
        f = self._file(rel)
        if not f.exists():
            return None
        previous = f.read_text(encoding="utf-8")
        f.unlink()
        rev = Revision(
            project_id=self.project.id,
            path=rel,
            previous=previous,
            content=None,
            author=author,
            reason=reason,
        )
        session.add(rev)
        session.flush()
        return rev

    def revert(self, session: Session, revision: Revision, *, author: str = "user") -> None:
        """Restore the file to its state before ``revision``."""
        reason = f"Undo revision #{revision.id}"
        if revision.previous is None:
            self.delete(session, revision.path, author=author, reason=reason)
        else:
            self.write(
                session, revision.path, revision.previous, author=author, reason=reason, validate=False
            )

    # ------------------------------------------------------------------ proposals

    def apply_change(self, path: str, content: str, mode: str) -> tuple[str | None, str]:
        """Return (current content, content after the change); after a delete it is ``""``."""
        current = self.read(path)
        if mode == "delete":
            return current, ""
        if mode == "replace":
            return current, content.rstrip("\n") + "\n"
        if current is None:
            title = slug_of_title(path)
            return current, f"# {title}\n\n{content.strip()}\n"
        return current, current.rstrip("\n") + "\n\n" + content.strip() + "\n"

    def propose(
        self,
        session: Session,
        *,
        path: str,
        content: str,
        mode: str = "append",
        reason: str = "",
        source: str,
        source_ref: str | None = None,
        agent: str | None = None,
    ) -> Proposal:
        rel = normalize_path(path)
        if mode == "append" and not rel.endswith(".md"):
            mode = "replace"  # YAML definitions are always replaced as a whole
        current, after = self.apply_change(rel, content, mode)
        if mode == "delete":
            if current is None:
                raise InvalidPath(f"{rel} does not exist")
            content = ""
        else:
            validate_file(rel, after)  # never queue a change that would break the file
        proposal = Proposal(
            project_id=self.project.id,
            path=rel,
            mode=mode,
            content=content.strip() if mode == "append" else after,
            reason=reason,
            source=source,
            source_ref=source_ref,
            agent=agent,
        )
        session.add(proposal)
        session.flush()
        return proposal

    def accept(
        self,
        session: Session,
        proposal: Proposal,
        *,
        edited_content: str | None = None,
        resolution: str = "accepted",
        author: str | None = None,
    ) -> Revision:
        if proposal.status != "pending":
            raise ValueError(f"Proposal {proposal.id} is already {proposal.status}")
        if edited_content is not None and proposal.mode != "delete":
            proposal.content = edited_content.strip() if proposal.mode == "append" else edited_content
        who = author or ("user" if edited_content is not None else f"agent:{proposal.agent or 'unknown'}")
        if proposal.mode == "delete":
            deleted = self.delete(session, proposal.path, author=who, reason=proposal.reason)
            if deleted is None:
                raise ValueError(f"{proposal.path} no longer exists")
            deleted.proposal_id = proposal.id
            rev = deleted
        else:
            _, new = self.apply_change(proposal.path, proposal.content, proposal.mode)
            rev = self.write(
                session, proposal.path, new, author=who, reason=proposal.reason, proposal_id=proposal.id
            )
        proposal.status = "accepted"
        proposal.resolution = resolution
        proposal.resolved_at = utcnow()
        return rev

    def reject(self, proposal: Proposal, resolution: str = "rejected") -> None:
        if proposal.status != "pending":
            raise ValueError(f"Proposal {proposal.id} is already {proposal.status}")
        proposal.status = "rejected"
        proposal.resolution = resolution
        proposal.resolved_at = utcnow()

    def pending(self, session: Session) -> list[Proposal]:
        return list(
            session.scalars(
                select(Proposal)
                .where(Proposal.project_id == self.project.id, Proposal.status == "pending")
                .order_by(Proposal.created_at)
            )
        )

    def with_overrides(self, overrides: dict[str, str | None]) -> Store:
        return Store(self.root, self.project, {**self.overrides, **overrides})


def slug_of_title(path: str) -> str:
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return stem.replace("-", " ").replace("_", " ").capitalize()
