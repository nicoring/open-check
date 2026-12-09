from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from open_checker.connectors.base import ConnectorError, ToolSpec, interpolate_env, python_signature
from open_checker.connectors.http import HTTPConnector
from open_checker.connectors.mcp import MCPConnector
from open_checker.demo.servers import build_server


def test_interpolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOKEN_X", "secret")
    assert interpolate_env({"h": ["Bearer ${TOKEN_X}", 1]}) == {"h": ["Bearer secret", 1]}


def test_python_signature() -> None:
    spec = ToolSpec(
        "usage",
        "",
        {
            "type": "object",
            "properties": {"account_id": {"type": "string"}, "days": {"type": "integer", "default": 7}},
            "required": ["account_id"],
        },
    )
    assert python_signature(spec) == "usage(account_id: str, days: int = 7)"


async def test_http_connector_routes_params() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "path": request.url.path})

    conn = HTTPConnector(
        "crm",
        config={
            "base_url": "https://api.example.test",
            "headers": {"Authorization": "Bearer t"},
            "endpoints": [
                {
                    "name": "get_account",
                    "path": "/accounts/{account_id}",
                    "params": {
                        "account_id": {"type": "string", "required": True},
                        "expand": {"type": "string"},
                    },
                },
                {"name": "create_note", "method": "POST", "path": "/notes"},
            ],
        },
        transport=httpx.MockTransport(handler),
    )
    async with conn:
        tools = await conn.list_tools()
        assert [t.name for t in tools] == ["get_account", "create_note"]
        assert tools[0].parameters["required"] == ["account_id"]
        res: Any = await conn.call("get_account", {"account_id": "a1", "expand": "contacts"})
        assert res == {"ok": True, "path": "/accounts/a1"}
        await conn.call("create_note", {"text": "hi"})
        with pytest.raises(ConnectorError, match="Missing path params"):
            await conn.call("get_account", {})
        with pytest.raises(ConnectorError, match="Unknown endpoint"):
            await conn.call("nope", {})
    assert seen[0].url.params["expand"] == "contacts"
    assert seen[0].headers["authorization"] == "Bearer t"
    assert json.loads(seen[1].content) == {"text": "hi"}


def test_http_connector_requires_base_url() -> None:
    with pytest.raises(ConnectorError):
        HTTPConnector("x", config={})


async def test_mcp_connector_with_demo_server() -> None:
    async with MCPConnector("crm", server=build_server("crm")) as conn:
        tools = await conn.list_tools()
        assert {t.name for t in tools} == {"list_accounts", "get_account", "log_task"}
        accounts = await conn.call("list_accounts", {})
        assert len(accounts) == 6
        with pytest.raises(ConnectorError):
            await conn.call("get_account", {"account_id": "nope"})


def test_mcp_connector_requires_url_or_command() -> None:
    with pytest.raises(ConnectorError):
        MCPConnector("x", config={})
