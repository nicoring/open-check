"""Unit tests of the building blocks: frames, definitions, the workspace store, query interpolation."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from open_checker.db import Database
from open_checker.frames import summarize, to_frames
from open_checker.knowledge.defs import (
    AgentDef,
    DefinitionError,
    agent_sections_changed,
    kind_of,
    parse_agent,
    parse_eval,
    parse_rule,
    validate_file,
)
from open_checker.knowledge.store import InvalidPath, Store, normalize_path
from open_checker.models import Project
from open_checker.runtime.queries import interpolate


def test_frames_from_common_shapes() -> None:
    rows = to_frames(
        [{"date": "2026-12-01", "users": 3, "ok": True}, {"date": "2026-12-02", "users": 4.5, "ok": False}]
    )
    assert [(f.name, f.type) for f in rows[0].fields] == [
        ("date", "time"),
        ("users", "number"),
        ("ok", "boolean"),
    ]
    wrapped = to_frames({"accounts": [{"id": "a"}], "tickets": [{"id": "t"}], "total": 2})
    assert [f.name for f in wrapped] == ["result", "accounts", "tickets"]
    total = wrapped[0].field("total")  # other fields are kept, as one row
    assert total is not None and total.values == [2]
    columns = to_frames({"x": [1, 2], "y": ["a", "b"]})
    assert columns[0].length == 2 and columns[0].fields[1].type == "string"
    assert to_frames({"customers": 6, "arr": 1.5})[0].length == 1
    assert to_frames(42)[0].fields[0].values == [42]
    explicit = to_frames({"name": "f", "fields": [{"name": "v", "values": [1, 2]}]})
    assert explicit[0].fields[0].type == "number"
    assert "users" in summarize(rows) and "2026-12-02" in summarize(rows)


def test_paths_and_kinds() -> None:
    assert normalize_path("Customers/Globex Corp") == "customers/globex-corp.md"
    assert normalize_path("dashboards/x.yaml") == "dashboards/x.yaml"
    with pytest.raises(InvalidPath):
        normalize_path("../..")
    assert [kind_of(p) for p in ("a.md", "rules/x.md", "agents/a.md", "evals/a/b.yaml")] == [
        "fact",
        "rule",
        "agent",
        "eval",
    ]


def test_agent_definition_round_trip() -> None:
    text = "---\nname: Churn watch\ntools: [sources, workspace]\ntriggers:\n  - {type: schedule, cron: '0 7 * * 1'}\n---\n\nWatch churn."
    a = parse_agent("agents/churn-watch.md", text)
    assert (a.slug, a.schedule, a.instructions, a.policy.facts) == (
        "churn-watch",
        "0 7 * * 1",
        "Watch churn.",
        "suggest",
    )
    again = parse_agent(a.path, a.to_file())
    assert again.model_dump() == a.model_dump()
    assert "policy" not in a.to_file()  # defaults stay implicit
    with pytest.raises(DefinitionError, match="tools"):
        parse_agent("agents/x.md", "---\ntools: [magic]\n---\n")
    with pytest.raises(ValueError, match="cron"):
        AgentDef.model_validate({"name": "x", "triggers": [{"type": "schedule"}]})


def test_goal_and_approach_sections() -> None:
    text = (
        "---\nname: CSM\n---\n\nIntro line.\n\n## Goal\n\nNo surprise churn.\n\n"
        "## Approach\n\n1. Check renewals.\n2. Check usage.\n\n### Detail\nkept in the approach\n\n"
        "## Tone\n\nBe brief."
    )
    a = parse_agent("agents/csm.md", text)
    assert a.goal == "No surprise churn."
    assert a.approach == "1. Check renewals.\n2. Check usage.\n\n### Detail\nkept in the approach"
    assert a.instructions == "Intro line.\n## Tone\n\nBe brief."
    again = parse_agent(a.path, a.to_file())
    assert (again.goal, again.approach, again.instructions) == (a.goal, a.approach, a.instructions)
    assert again.to_file() == a.to_file()  # stable once normalized

    # notes without a heading get one, so they are not read back as part of the approach
    b = AgentDef(name="x", goal="G", approach="1. A", instructions="Plain notes.")
    assert "## Notes\n\nPlain notes." in b.to_file()
    b2 = parse_agent("agents/x.md", b.to_file())
    assert (b2.approach, b2.instructions) == ("1. A", "Plain notes.")
    # agents without sections keep their body as instructions
    assert parse_agent("agents/y.md", "Just do it.").instructions == "Just do it."
    with pytest.raises(DefinitionError, match="Goal"):
        parse_agent("agents/z.md", "---\ngoal: x\n---\n")

    assert agent_sections_changed(a, a.model_copy(update={"approach": "1. New"})) == {"approach"}
    assert agent_sections_changed(a, a.model_copy(update={"goal": "Other"})) == {"goal"}
    assert agent_sections_changed(a, a.model_copy(update={"model": "x"})) == {"other"}


def test_rules_and_eval_cases() -> None:
    rule = parse_rule("rules/x.md", "---\napplies_to: [a]\nexpires: 2027-01-01\n---\nDon't flag X.")
    assert rule.active("a", date(2026, 12, 31)) and not rule.active("b", date(2026, 12, 31))
    assert not rule.active("a", date(2027, 1, 2))
    with pytest.raises(DefinitionError):
        parse_rule("rules/x.md", "---\nexpires: 2027-01-01\n---\n")
    case = parse_eval("evals/agent-a/c.yaml", "title: t\nexpect:\n  - finding: x\n  - max_tool_calls: 5")
    assert case.agent == "agent-a" and [e.describe() for e in case.expect] == [
        "finding: x",
        "max tool calls: 5",
    ]
    with pytest.raises(DefinitionError, match="exactly one"):
        parse_eval("evals/a/c.yaml", "title: t\nexpect:\n  - {finding: x, mentions: y}")
    with pytest.raises(DefinitionError):
        validate_file("dashboards/x.md", "")


def test_store_revisions_proposals_and_overlays(tmp_path: Path) -> None:
    db = Database(None)
    db.create_all()
    with db.session() as s:
        project = Project(slug="p", name="P")
        s.add(project)
        s.flush()
        store = Store(tmp_path, project)
        store.write(s, "customers/a.md", "# A\n", author="user")
        p = store.propose(
            s, path="customers/a.md", content="- renews soon", reason="r", source="run", agent="x"
        )
        current, after = store.apply_change(p.path, p.content, p.mode)
        assert current == "# A\n" and after == "# A\n\n- renews soon\n"
        store.accept(s, p)
        assert store.read("customers/a.md") == after
        with pytest.raises(DefinitionError):  # a change that would break a definition is never queued
            store.propose(
                s, path="agents/a.md", content="---\ntools: [nope]\n---\n", mode="replace", source="run"
            )

        rule = store.propose(s, path="rules/r.md", content="Be brief.", source="chat")
        assert store.apply_change(rule.path, rule.content, rule.mode)[1].startswith("# R")

        view = store.with_overrides({"customers/a.md": "# changed\n", "new.md": "# new\n"})
        assert view.read("customers/a.md") == "# changed\n" and "new.md" in view.paths()
        assert store.read("customers/a.md") == after and "new.md" not in store.paths()

        revs = []
        from sqlalchemy import select

        from open_checker.models import Revision

        revs = list(s.scalars(select(Revision).order_by(Revision.id)))
        assert [r.author for r in revs] == ["user", "agent:x"]
        store.revert(s, revs[-1])
        assert store.read("customers/a.md") == "# A\n"
        assert store.search("renews") == []

        # deleting is a proposal too, and the revision keeps the content for undo
        store.write(s, "rules/r.md", "Be brief.", author="user")
        gone = store.propose(s, path="rules/r.md", content="", mode="delete", source="run")
        with pytest.raises(InvalidPath):
            store.propose(s, path="rules/missing.md", content="", mode="delete", source="run")
        rev = store.accept(s, gone)
        assert store.read("rules/r.md") is None and rev.previous == "Be brief.\n" and rev.content is None


def test_interpolation_keeps_types() -> None:
    v = {"customer": "acme", "days": 7}
    assert interpolate(
        {"account_id": "${customer}", "days": "${days}", "q": "x ${customer} ${missing}"}, v
    ) == {
        "account_id": "acme",
        "days": 7,
        "q": "x acme ${missing}",
    }
