"""The real-LLM path, driven by a scripted FunctionModel instead of a provider."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select

from open_checker.config import Settings
from open_checker.db import Database
from open_checker.demo.seed import seed_demo
from open_checker.models import InsightRecord, Run, RunEvent, WikiProposal
from open_checker.runtime import agent as agent_mod
from open_checker.runtime.runner import Runtime

SEEN_INSTRUCTIONS: list[str] = []


def scripted_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    SEEN_INSTRUCTIONS.append(info.instructions or "")
    returns = [p for p in messages[-1].parts if isinstance(p, ToolReturnPart)]
    if not returns:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "run_code",
                    {"code": "import crm\naccts = await crm.list_accounts()\n[a['id'] for a in accts]"},
                ),
                ToolCallPart("wiki_read", {"page": "overview.md"}),
            ]
        )
    if any(r.tool_name == "run_code" for r in returns):
        code_out = next(r for r in returns if r.tool_name == "run_code").content
        assert "copperleaf" in str(code_out)
        return ModelResponse(
            parts=[
                ToolCallPart("call_tool", {"source": "support", "tool": "list_tickets", "args": {"days": 3}})
            ]
        )
    n_prev = sum("Insights reported by the previous run" in i for i in SEEN_INSTRUCTIONS)
    insights: list[dict[str, Any]] = [
        {
            "key": "copperleaf:exports",
            "title": "Exports failing for Copperleaf",
            "severity": "high",
            "summary": "s",
            "evidence": [{"source": "support", "detail": "4 tickets"}],
        }
    ]
    if n_prev == 0:
        insights.append(
            {"key": "granite:seats", "title": "Granite near seat limit", "severity": "low", "summary": "s"}
        )
    return ModelResponse(
        parts=[
            ToolCallPart(
                info.output_tools[0].name,
                {
                    "headline": "Copperleaf exports are failing",
                    "health": "critical",
                    "tldr": ["Fix exports"],
                    "insights": insights,
                    "blocks": [{"type": "markdown", "body": "hello"}],
                    "learnings": [
                        {
                            "page": "customers/copperleaf",
                            "title": "Copperleaf",
                            "content": "- heavy exporter",
                            "reason": "r",
                        },
                        {"page": "///", "title": "bad", "content": "x", "reason": "invalid path is dropped"},
                    ],
                },
            )
        ]
    )


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> None:
    SEEN_INSTRUCTIONS.clear()
    monkeypatch.setattr(agent_mod, "resolve_model", lambda model, mode: FunctionModel(scripted_llm))


async def test_llm_run_tracks_insights_across_runs(llm: None, settings: Settings, db: Database) -> None:
    with db.session() as s:
        project = seed_demo(s, settings.wiki_root)
        flow_id = project.flows[0].id
    rt = Runtime(db, Settings(data_dir=settings.data_dir, default_model="anthropic:claude-opus-5-5"))
    await rt.start()
    try:
        first = rt.start_run(flow_id)
        await rt.wait_idle()
        second = rt.start_run(flow_id)
        await rt.wait_idle()
    finally:
        await rt.stop()

    instructions = SEEN_INSTRUCTIONS[0]
    assert "Daily customer health" in instructions  # flow instructions
    assert "Company overview" in instructions  # knowledge base
    assert "await crm.list_accounts()" in instructions  # code-mode API
    assert "How to write the report" in instructions
    assert any("key=`granite:seats`" in i for i in SEEN_INSTRUCTIONS)  # previous insights fed back

    with db.session() as s:
        r1, r2 = s.get(Run, first), s.get(Run, second)
        assert r1 is not None and r2 is not None
        assert r1.status == "succeeded", r1.error
        assert r1.model == "anthropic:claude-opus-5-5"
        assert r1.usage["requests"] == 3
        states = {
            i.key: i.state for i in s.scalars(select(InsightRecord).where(InsightRecord.run_id == second))
        }
        assert states == {"copperleaf:exports": "ongoing", "granite:seats": "resolved"}
        proposals = list(s.scalars(select(WikiProposal)))
        assert {p.page for p in proposals} == {"customers/copperleaf.md"}
        titles = [e.title for e in s.scalars(select(RunEvent).where(RunEvent.run_id == first))]
        assert "crm.list_accounts" in titles  # via code mode
        assert "support.list_tickets" in titles  # via direct call_tool
        assert "Read overview.md" in titles
