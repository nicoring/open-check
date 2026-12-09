"""The real-LLM path, driven by scripted FunctionModels instead of a provider.

These tests check what a real model would see (instructions assembled from workspace files) and
that every tool behaves as documented: approvals, proposals, dashboards, hand-overs, schemas.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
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

    def resolve(model: str, agent: Any, *, reflect: bool = False, **_: Any) -> FunctionModel:
        def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            SEEN.append(info)
            return SCRIPTS[f"reflect:{agent.slug}" if reflect else agent.slug](messages, info)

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

    SCRIPTS["customer-success"] = check
    SCRIPTS["triage"] = lambda m, i: _final(i, document="# triage")
    first = runtime.start_run(project.id, "customer-success")
    await runtime.wait_idle()
    second = runtime.start_run(project.id, "customer-success")
    await runtime.wait_idle()

    text = SEEN[0].instructions or ""
    assert "How this workspace works" in text  # mechanics (code)
    assert "## You are: Customer success manager" in text  # agent definition (file)
    assert "## Your goal (set by the team" in text and "Renewals at risk" in text
    assert "## Your approach (learned" in text and "Rule out broken tracking" in text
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


async def test_approval_pauses_the_run_and_resumes_it(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    with runtime.db.session() as s:
        support = s.scalars(select(Connector).where(Connector.name == "support")).one()
        support.tool_policy = {"list_tickets": "ask", "nps_responses": "block"}
    seen_after: list[dict[str, str]] = []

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
                    ToolCallPart("run_code", {"code": "import support\nawait support.list_tickets(days=1)"}),
                ]
            )
        by_tool = {f"{r.tool_name}:{r.tool_call_id}": str(r.content) for r in returns}
        seen_after.append(by_tool)
        return _final(info, document="ok", findings=[])

    SCRIPTS["customer-success"] = check
    run_id = runtime.start_run(project.id, "customer-success")
    await runtime.wait_idle()
    assert "nps_responses" not in (SEEN[0].instructions or "")  # blocked tools are hidden
    assert "needs approval for: list_tickets" in (SEEN[0].instructions or "")

    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "waiting", run and run.error
        assert run.state is not None and run.state["history"]
        action = s.scalars(select(ActionRequest)).one()
        assert (action.tool, action.status, action.reason) == ("list_tickets", "pending", "check escalations")
        assert action.tool_call_id is not None and action.args == {"days": 2}
        props = list(s.scalars(select(Proposal)))
        assert [(p.path, p.status, p.agent) for p in props] == [
            ("customers/granite.md", "pending", "customer-success")
        ]
        aid = action.id
    assert not seen_after  # the model was not called again while waiting

    await runtime.decide_action(aid, approve=True)
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "succeeded", run and run.error
        assert run.state is None
        action = s.get(ActionRequest, aid)
        assert action is not None and action.status == "approved"
        assert action.result is not None and isinstance(action.result["value"], list)
        titles = [e.title for e in s.scalars(select(RunEvent).where(RunEvent.run_id == run_id))]
        assert "Resumed after the approval decision" in titles
    (after,) = seen_after
    texts = list(after.values())
    assert any('"subject"' in t for t in texts)  # the approved call's result reached the model
    assert any("blocked by the source's tool policy" in t for t in texts)
    code = next(t for k, t in after.items() if k.startswith("run_code"))
    assert "needs human approval" in code and "call_tool" in code  # code can't wait for a human


async def test_rejected_call_tells_the_agent_why(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    with runtime.db.session() as s:
        crm = s.scalars(select(Connector).where(Connector.name == "crm")).one()
        assert crm.tool_policy == {"log_task": "ask"}
    answers: list[str] = []

    def check(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _returns(messages)
        if not returns:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "call_tool",
                        {
                            "source": "crm",
                            "tool": "log_task",
                            "args": {"account_id": "dunmore", "owner": "Priya", "title": "Call"},
                            "reason": "renewal risk",
                        },
                    )
                ]
            )
        answers.append(str(returns[0].content))
        return _final(info, document="done", findings=[])

    SCRIPTS["customer-success"] = check
    SCRIPTS["triage"] = lambda m, i: _final(i, document="# triage")
    run_id = runtime.start_run(project.id, "customer-success")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        aid = s.scalars(select(ActionRequest.id)).one()
    await runtime.decide_action(aid, approve=False, note="Priya is on leave, ask Maya")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None and run.status == "succeeded", run and run.error
        action = s.get(ActionRequest, aid)
        assert action is not None and (action.status, action.result) == ("rejected", None)
    assert answers == [
        "A human rejected this call; it was not executed. They said: Priya is on leave, ask Maya"
    ]


async def test_conversations_queue_approvals_instead_of_pausing(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, _ = rt
    with runtime.db.session() as s:
        support = s.scalars(select(Connector).where(Connector.name == "support")).one()
        support.tool_policy = {"list_tickets": "ask"}

    def chat(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _returns(messages)
        if not returns:
            return ModelResponse(
                parts=[ToolCallPart("call_tool", {"source": "support", "tool": "list_tickets", "args": {}})]
            )
        return ModelResponse(parts=[TextPart(str(returns[0].content))])

    SCRIPTS["analyst"] = chat
    runtime.start_conversation(project, agent="analyst", title="t", message="tickets?")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        action = s.scalars(select(ActionRequest)).one()
        assert action.tool_call_id is None and action.status == "pending"
        aid = action.id
    await runtime.decide_action(aid, approve=True)
    with runtime.db.session() as s:
        action = s.get(ActionRequest, aid)
        assert action is not None and action.status == "approved"
        assert action.result is not None and isinstance(action.result["value"], list)


async def test_reflection_improves_the_approach_within_policy(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, store = rt
    agent = store.agent("customer-success")
    _write(
        runtime,
        project,
        agent.path,
        agent.model_copy(update={"policy": agent.policy.model_copy(update={"approach": "auto"})}).to_file(),
    )
    _write(runtime, project, "rules/csm-only.md", "---\napplies_to: [customer-success]\n---\nSkip trials.")
    SCRIPTS["customer-success"] = lambda m, i: _final(
        i, document="# day", findings=[{"key": "granite:seats", "title": "Seats", "summary": "s"}]
    )
    SCRIPTS["triage"] = lambda m, i: _final(i, document="# triage")
    run_id = runtime.start_run(project.id, "customer-success")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        f = s.scalars(select(Finding).where(Finding.run_id == run_id)).one()
        f.feedback, f.feedback_note = "not_useful", "Granite always runs near the limit"

    def reflect(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        text = info.instructions or ""
        if not _returns(messages):
            assert "## Reflection (this run)" in text and "## Your goal" in text
            assert f"### Run {run_id}" in text
            assert "team rated it not_useful: Granite always runs near the limit" in text
            assert "rules/csm-only.md: Skip trials." in text
            assert [t.name for t in info.function_tools if t.name in ("call_tool", "run_code")] == []
            assert set((info.output_tools[0].parameters_json_schema or {})["properties"]) == {"document"}
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "update_approach",
                        {
                            "approach": "1. Check renewals.\n2. Granite near its limit is normal.",
                            "reason": "fb",
                        },
                    ),
                    ToolCallPart(
                        "propose_change",
                        {"path": "rules/csm-only.md", "content": "", "mode": "delete", "reason": "folded"},
                    ),
                ]
            )
        return _final(
            info, document="# Reflection\n" + " | ".join(str(r.content) for r in _returns(messages))
        )

    SCRIPTS["reflect:customer-success"] = reflect
    refl = runtime.start_reflection(project.id, "customer-success")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, refl)
        assert run is not None and run.status == "succeeded", run and run.error
        assert "Applied the change to agents/customer-success.md" in (run.document or "")
        props = {p.path: p for p in s.scalars(select(Proposal))}
        assert props["agents/customer-success.md"].status == "accepted"
        assert (props["rules/csm-only.md"].status, props["rules/csm-only.md"].mode) == ("pending", "delete")
        assert s.scalars(select(Finding).where(Finding.run_id == refl)).all() == []
    updated = runtime.store(project).agent("customer-success")
    assert updated.approach.endswith("Granite near its limit is normal.")
    assert updated.goal == agent.goal

    # a goal change is never applied without a human, whatever the policy says
    SCRIPTS["reflect:customer-success"] = lambda m, i: (
        ModelResponse(
            parts=[
                ToolCallPart(
                    "propose_change",
                    {
                        "path": "agents/customer-success.md",
                        "content": updated.model_copy(update={"goal": "Grow ARR."}).to_file(),
                        "mode": "replace",
                        "reason": "r",
                    },
                )
            ]
        )
        if not _returns(m)
        else _final(i, document=str(_returns(m)[0].content))
    )
    refl2 = runtime.start_reflection(project.id, "customer-success")
    await runtime.wait_idle()
    with runtime.db.session() as s:
        run = s.get(Run, refl2)
        assert run is not None and "once a human approves it" in (run.document or "")
        assert f"### Run {run_id}" not in str(SEEN[-2].instructions)  # only what happened since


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


async def test_agents_save_and_reuse_code_snippets(rt: tuple[Runtime, Project, Store]) -> None:
    runtime, project, store = rt
    code = "import crm\naccounts = await crm.list_accounts()\n[a['id'] for a in accounts][:limit]"

    def explore(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = _returns(messages)
        if "## Saved snippets" not in (info.instructions or ""):
            if not returns:
                return ModelResponse(parts=[ToolCallPart("run_code", {"code": "limit = 3\n" + code})])
            if returns[0].tool_name == "run_code":
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            "save_snippet",
                            {
                                "name": "Account IDs",
                                "code": code,
                                "description": "the first `limit` account ids",
                                "params": ["limit"],
                            },
                        )
                    ]
                )
            return _final(info, document="# saved")
        if not returns:
            return ModelResponse(
                parts=[ToolCallPart("run_snippet", {"name": "account-ids", "params": {"limit": 2}})]
            )
        return _final(info, document=f"# reused\n{returns[0].content}")

    SCRIPTS["explore"] = explore
    first = runtime.start_run(project.id, "explore")
    await runtime.wait_idle()
    saved = store.saved_query("account-ids")
    assert saved.params == ["limit"] and saved.query.code and "crm.list_accounts" in saved.query.code
    with runtime.db.session() as s:
        p = s.scalars(select(Proposal).where(Proposal.path == "queries/account-ids.yaml")).one()
        assert p.status == "accepted"  # snippets are the agent's working memory: applied by default
        first_run = s.get(Run, first)
        assert first_run is not None and first_run.status == "succeeded"

    second = runtime.start_run(project.id, "explore")
    await runtime.wait_idle()
    assert "- account-ids(limit): the first `limit` account ids" in (SEEN[-2].instructions or "")
    with runtime.db.session() as s:
        run = s.get(Run, second)
        assert run is not None
        assert run.status == "succeeded", run.error
        assert run.document == '# reused\nresult:\n["brightline", "copperleaf"]'
