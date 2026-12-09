"""The real-LLM path, driven by scripted FunctionModels instead of a provider.

These tests check what a real model would see (instructions assembled from workspace files) and
that every tool behaves as documented: approvals, proposals, dashboards, hand-overs, schemas.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select

from open_checker.config import Settings
from open_checker.db import Database
from open_checker.demo.seed import seed_demo
from open_checker.knowledge.defs import parse_agent
from open_checker.knowledge.store import Store
from open_checker.models import ActionRequest, Connector, Finding, Project, Proposal, Run, RunEvent
from open_checker.runtime import agent as agent_mod
from open_checker.runtime.runner import Runtime

Script = Callable[[list[ModelMessage], AgentInfo], ModelResponse]
SEEN: list[AgentInfo] = []
SCRIPTS: dict[str, Script] = {}


def _returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [p for p in messages[-1].parts if isinstance(p, ToolReturnPart)]


def _all_returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]


def _final(info: AgentInfo, **payload: Any) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> None:
    SEEN.clear()
    SCRIPTS.clear()

    def resolve(model: str, agent: Any) -> FunctionModel:
        def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            SEEN.append(info)
            return SCRIPTS[agent.slug](messages, info)

        return FunctionModel(fn)

    monkeypatch.setattr(agent_mod, "resolve_model", resolve)


@pytest.fixture
async def rt(llm: None, settings: Settings, db: Database) -> AsyncIterator[tuple[Runtime, Project, Store]]:
    with db.session() as s:
        project = seed_demo(s, settings.workspace_root)
        s.flush()
        s.expunge(project)
    runtime = Runtime(
        db,
        Settings(data_dir=settings.data_dir, default_model="anthropic:claude-opus-5-5"),
        today=lambda: date(2026, 12, 9),
    )
    await runtime.start()
    try:
        yield runtime, project, runtime.store(project)
    finally:
        await runtime.stop()


def _write(rt: Runtime, project: Project, path: str, content: str) -> None:
    with rt.db.session() as s:
        rt.store(project).write(s, path, content, author="user")


async def test_instructions_come_from_workspace_files(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _store = rt
    _write(
        runtime, project, "rules/no-weekends.md", "---\nexpires: 2027-02-01\n---\nIgnore weekend usage dips."
    )
    _write(runtime, project, "rules/expired.md", "---\nexpires: 2026-01-01\n---\nThis rule has expired.")
    _write(
        runtime, project, "rules/other-agent.md", "---\napplies_to: [reliability]\n---\nOnly for reliability."
    )

    def check(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _returns(messages)
        if not returns:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "run_code", {"code": "import crm\n[a['id'] for a in await crm.list_accounts()]"}
                    ),
                    ToolCallPart("read_page", {"path": "overview.md"}),
                    ToolCallPart(
                        "call_tool", {"source": "support", "tool": "list_tickets", "args": {"days": 3}}
                    ),
                ]
            )
        runs = sum(1 for i in SEEN if "Findings you reported last time" in (i.instructions or ""))
        findings = [
            {"key": "copperleaf:exports", "title": "Exports failing", "summary": "s", "labels": ["High"]}
        ]
        if runs == 0:
            findings.append(
                {"key": "granite:seats", "title": "Near seat limit", "summary": "s", "labels": ["low"]}
            )
        doc = "# Exports\n\n```panel\ntitle: Usage\nviz: timeseries\nquery: {source: warehouse, tool: daily_usage, args: {account_id: copperleaf, days: 5}}\n```\n"
        return _final(info, document=doc, findings=findings)

    SCRIPTS["daily-customer-health"] = check
    SCRIPTS["triage"] = lambda m, i: _final(i, document="# triage")
    first = runtime.start_run(project.id, "daily-customer-health")
    await runtime.wait_idle()
    second = runtime.start_run(project.id, "daily-customer-health")
    await runtime.wait_idle()

    text = SEEN[0].instructions or ""
    assert "How this workspace works" in text  # mechanics (code)
    assert "## You are: Daily customer health" in text  # agent instructions (file)
    assert "Combine signals across sources" in text
    assert "<skill path='playbooks/briefing-style.md'>" in text  # skills loaded up front
    assert "playbooks/learning-normal.md" in text  # other playbooks indexed
    assert "Ignore weekend usage dips. (until 2027-02-01)" in text  # active rule
    assert "This rule has expired" not in text and "Only for reliability" not in text
    assert "Company overview" in text  # facts
    assert "await crm.list_accounts()" in text and "await dashboards.run(" in text  # code mode API
    assert "customer-health: Customer health — variables: $customer" in text  # dashboards
    assert "Today is 2026-12-09" in text
    assert any("key=`granite:seats`" in (i.instructions or "") for i in SEEN)  # continuity context

    with runtime.db.session() as s:
        r1 = s.get(Run, first)
        assert r1 is not None and r1.status == "succeeded", r1 and r1.error
        assert r1.model == "anthropic:claude-opus-5-5"
        assert r1.panels[0]["frames"][0]["fields"][1]["name"] == "date"
        states = {
            f.key: (f.state, f.labels) for f in s.scalars(select(Finding).where(Finding.run_id == second))
        }
        assert states == {"copperleaf:exports": ("ongoing", ["high"]), "granite:seats": ("resolved", ["low"])}
        titles = [e.title for e in s.scalars(select(RunEvent).where(RunEvent.run_id == first))]
        assert {"crm.list_accounts", "support.list_tickets", "Read overview.md"} <= set(titles)


async def test_approvals_blocking_and_proposals(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    with runtime.db.session() as s:
        support = s.scalars(select(Connector).where(Connector.name == "support")).one()
        support.tool_policy = {"list_tickets": "ask", "nps_responses": "block"}

    def check(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _all_returns(messages)
        if not returns:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "call_tool",
                        {
                            "source": "support",
                            "tool": "list_tickets",
                            "args": {"days": 2},
                            "reason": "check escalations",
                        },
                    ),
                    ToolCallPart("call_tool", {"source": "support", "tool": "nps_responses", "args": {}}),
                    ToolCallPart(
                        "propose_change",
                        {
                            "path": "dashboards/bad.yaml",
                            "content": "title: x\npanels: [{viz: bar}]",
                            "reason": "r",
                        },
                    ),
                    ToolCallPart(
                        "propose_change",
                        {"path": "customers/granite", "content": "- likes dashboards", "reason": "seen"},
                    ),
                ]
            )
        texts = {r.tool_name + str(i): str(r.content) for i, r in enumerate(returns)}
        approval = next(t for k, t in texts.items() if k.startswith("call_tool") and "approval" in t)
        assert "has NOT been executed" in approval
        blocked = next(t for k, t in texts.items() if k.startswith("call_tool") and "blocked" in t)
        assert "blocked by the source's tool policy" in blocked
        assert any("was not accepted" in t for k, t in texts.items() if k.startswith("propose_change"))
        return _final(info, document="ok", findings=[])

    SCRIPTS["daily-customer-health"] = check
    run_id = runtime.start_run(project.id, "daily-customer-health")
    await runtime.wait_idle()
    assert "nps_responses" not in (SEEN[0].instructions or "")  # blocked tools are hidden
    assert "needs approval for: list_tickets" in (SEEN[0].instructions or "")

    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "succeeded", run and run.error
        action = s.scalars(select(ActionRequest)).one()
        assert (action.tool, action.status, action.reason) == ("list_tickets", "pending", "check escalations")
        props = list(s.scalars(select(Proposal)))
        assert [(p.path, p.status, p.agent) for p in props] == [
            ("customers/granite.md", "pending", "daily-customer-health")
        ]
        aid = action.id
    await runtime.execute_action(aid)
    with runtime.db.session() as s:
        action = s.get(ActionRequest, aid)
        assert action is not None and action.status == "approved"
        assert action.result is not None and isinstance(action.result["value"], list)


async def test_dashboards_handover_and_schema(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _store = rt
    agent = parse_agent(
        "agents/digest.md",
        "---\nname: Digest\ntools: [dashboards, agents, code]\noutput:\n  schema:\n    type: object\n    required: [at_risk]\n    properties: {at_risk: {type: array}}\n---\nSummarize.",
    )
    _write(runtime, project, "agents/digest.md", agent.to_file())
    calls = {"n": 0}

    def digest(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls["n"] += 1
        returns = _returns(messages)
        if calls["n"] == 1:
            assert "data" in (info.output_tools[0].parameters_json_schema or {}).get("properties", {})
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "run_dashboard", {"slug": "customer-health", "variables": {"customer": "copperleaf"}}
                    ),
                    ToolCallPart(
                        "run_code",
                        {
                            "code": "import dashboards\nr = await dashboards.run(slug='portfolio')\n[p['title'] for p in r]"
                        },
                    ),
                    ToolCallPart("run_agent", {"slug": "explore", "input": "look at granite"}),
                ]
            )
        if calls["n"] == 2:
            by_tool = {r.tool_name: str(r.content) for r in returns}
            assert "variable customer = 'copperleaf'" in by_tool["run_dashboard"]
            assert "Daily active users" in by_tool["run_dashboard"]
            assert "ARR by customer" in by_tool["run_code"]
            assert "Agent explore" in by_tool["run_agent"] and "explored granite" in by_tool["run_agent"]
            return _final(info, document="# Digest", data={})  # missing required key → retry
        return _final(info, document="# Digest", data={"at_risk": ["copperleaf"]})

    SCRIPTS["digest"] = digest
    SCRIPTS["explore"] = lambda m, i: _final(i, document="explored granite")
    run_id = runtime.start_run(project.id, "digest")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "succeeded", run and run.error
        assert run.data == {"at_risk": ["copperleaf"]}
        child = s.scalars(select(Run).where(Run.parent_run_id == run_id)).one()
        assert (child.agent, child.trigger, child.input) == ("explore", "agent", "look at granite")
    assert calls["n"] == 3


async def test_invalid_panel_is_sent_back_to_the_model(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    attempts: list[int] = []

    def explore(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        attempts.append(1)
        if len(attempts) == 1:
            return _final(info, document="```panel\nviz: pie\n```")
        assert "Panel #1 is invalid" in str(messages[-1].parts[0])
        return _final(info, document="fine")

    SCRIPTS["explore"] = explore
    run_id = runtime.start_run(project.id, "explore")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "succeeded" and run.document == "fine"


async def test_chat_uses_text_output(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    SCRIPTS["analyst"] = lambda m, i: ModelResponse(
        parts=[TextPart(f"tools: {sorted(t.name for t in i.function_tools)}")]
    )
    cid = runtime.start_conversation(project, agent=None, title="t", message="hi")
    await runtime.wait_idle()
    from open_checker.models import ChatMessage

    with runtime.db.session() as s:
        reply = s.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == cid, ChatMessage.role == "assistant")
        ).one()
        assert reply.status == "done"
        assert "recent_feedback" in reply.content and "propose_change" in reply.content
    assert "## Conversation" in (SEEN[0].instructions or "")
