from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from open_checker.db import Database
from open_checker.domain import LearningProposal
from open_checker.knowledge.wiki import InvalidPagePath, Wiki, normalize_page_path
from open_checker.models import Project, WikiRevision


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("baselines", "baselines.md"),
        ("Customers/Copperleaf Health.md", "customers/copperleaf-health.md"),
        ("/notes/", "notes.md"),
        ("../../etc/passwd", "etc/passwd.md"),
    ],
)
def test_normalize_page_path(raw: str, expected: str) -> None:
    assert normalize_page_path(raw) == expected


def test_invalid_path_rejected() -> None:
    with pytest.raises(InvalidPagePath):
        normalize_page_path("///")


def test_write_creates_revision_and_revert(tmp_path: Path, db: Database, project: Project) -> None:
    wiki = Wiki(tmp_path, project)
    with db.session() as s:
        wiki.write(s, "a.md", "# A\nfirst", author="user")
        wiki.write(s, "a.md", "# A\nsecond", author="agent", reason="update")
    assert wiki.read("a.md") == "# A\nsecond\n"
    with db.session() as s:
        revs = list(s.scalars(select(WikiRevision).order_by(WikiRevision.id)))
        assert [r.author for r in revs] == ["user", "agent"]
        wiki.revert(s, revs[1])
    assert wiki.read("a.md") == "# A\nfirst\n"
    with db.session() as s:
        first = s.scalars(select(WikiRevision).order_by(WikiRevision.id)).first()
        assert first is not None
        wiki.revert(s, first)  # reverting the creation deletes the page
    assert wiki.read("a.md") is None


def test_proposals_need_review_unless_auto_apply(tmp_path: Path, db: Database, project: Project) -> None:
    wiki = Wiki(tmp_path, project)
    learning = LearningProposal(page="customers/x", title="X", content="- likes exports", reason="r")
    with db.session() as s:
        p = wiki.propose(s, learning, source="run")
        assert p.status == "pending"
        assert wiki.read("customers/x.md") is None
        current, after = wiki.preview_proposal(p.page, p.title, p.content)
        assert current is None
        assert after == "# X\n\n- likes exports\n"
        wiki.accept(s, p, edited_content="- likes CSV exports")
        assert p.status == "accepted"
    assert wiki.read("customers/x.md") == "# X\n\n- likes CSV exports\n"

    with db.session() as s:
        proj = s.merge(project)
        proj.auto_apply_learnings = True
        auto_wiki = Wiki(tmp_path, proj)
        p2 = auto_wiki.propose(s, learning, source="run")
        assert p2.status == "accepted"
        with pytest.raises(ValueError, match="already accepted"):
            auto_wiki.reject(p2)
    assert "likes exports" in (wiki.read("customers/x.md") or "")


def test_search_and_render(tmp_path: Path, db: Database, project: Project) -> None:
    wiki = Wiki(tmp_path, project)
    with db.session() as s:
        wiki.write(
            s, "customers/copperleaf.md", "# Copperleaf\nRenewal in March. Export heavy.", author="user"
        )
        wiki.write(s, "baselines.md", "# Baselines\nNormal DAU 290.", author="user")
    hits = wiki.search("copperleaf export")
    assert hits[0].path == "customers/copperleaf.md"
    assert wiki.search("zzz") == []
    rendered = wiki.render_for_prompt()
    assert "<page path='baselines.md'>" in rendered
    index = wiki.render_for_prompt(max_chars=10)
    assert "too large" in index and "customers/copperleaf.md" in index
