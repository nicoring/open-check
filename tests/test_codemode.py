from __future__ import annotations

from typing import Any

from open_checker.connectors.registry import ConnectorSet
from open_checker.models import Connector
from open_checker.runtime.codemode import CodeSandbox, code_mode_api_doc
from open_checker.runtime.trace import Recorder


def _rows(*sources: str) -> list[Connector]:
    return [
        Connector(id=i, project_id=1, name=s, kind="demo", description=s, config={"source": s})
        for i, s in enumerate(sources, 1)
    ]


async def test_sandbox_fans_out_and_keeps_state(monty_pool: Any) -> None:
    rec = Recorder()
    async with ConnectorSet(_rows("crm", "warehouse")) as cs:
        doc = code_mode_api_doc(cs)
        assert "await warehouse.daily_usage(account_id: Any = None, days: int = 14)" in doc
        async with CodeSandbox(monty_pool, cs, rec) as sb:
            out = await sb.run(
                "import asyncio, crm, warehouse\n"
                "accounts, usage = await asyncio.gather(crm.list_accounts(), warehouse.daily_usage(days=3))\n"
                "print('accounts', len(accounts))\n"
                "n = len(usage)\n"
                "{'n': n}"
            )
            assert "accounts 6" in out
            assert '"n": 18' in out
            # variables persist across calls within one run
            out2 = await sb.run("n * 2")
            assert "36" in out2
    tool_steps = [s for s in rec.steps if s.type == "tool"]
    assert {s.title for s in tool_steps} == {"crm.list_accounts", "warehouse.daily_usage"}
    assert all(s.duration_ms is not None for s in rec.steps)


async def test_sandbox_reports_errors_readably(monty_pool: Any) -> None:
    rec = Recorder()
    async with ConnectorSet(_rows("crm")) as cs, CodeSandbox(monty_pool, cs, rec) as sb:
        out = await sb.run("import crm\nawait crm.get_account(account_id='nope')")
        assert "error:" in out and "Unknown account_id" in out
        out = await sb.run("1/0")
        assert "ZeroDivisionError" in out
        out = await sb.run("import crm\nawait crm.list_accounts('positional')")
        assert "keyword arguments only" in out
    code_steps = [s for s in rec.steps if s.type == "code"]
    assert [s.ok for s in code_steps] == [False, False, False]


async def test_broken_connector_does_not_break_the_set() -> None:
    bad = Connector(id=9, project_id=1, name="broken", kind="mcp", config={"url": "http://127.0.0.1:9/mcp"})
    async with ConnectorSet([*_rows("crm"), bad]) as cs:
        assert "crm" in cs.connectors
        assert "broken" in cs.errors
