"""Build live connectors from their stored configuration, record what they return, replay it."""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from ..models import Connector as ConnectorRow
from .base import Connector, ConnectorError, ToolSpec
from .http import HTTPConnector
from .mcp import MCPConnector

CONNECTOR_KINDS = ("mcp", "http", "demo")
TOOL_POLICIES = ("allow", "ask", "block")


def build_connector(row: ConnectorRow) -> Connector:
    if row.kind == "mcp":
        return MCPConnector(row.name, row.description, config=row.config)
    if row.kind == "http":
        return HTTPConnector(row.name, row.description, config=row.config)
    if row.kind == "demo":
        from ..demo.servers import build_server

        return MCPConnector(row.name, row.description, server=build_server(row.config["source"]))
    raise ConnectorError(f"Unknown connector kind {row.kind!r}")


class ApprovalRequired(Exception):
    """The tool's policy is ``ask``: a human has to approve this call."""

    def __init__(self, source: str, tool: str, args: dict[str, Any]) -> None:
        super().__init__(f"{source}.{tool} requires human approval")
        self.source, self.tool, self.call_args = source, tool, args


def call_key(source: str, tool: str, args: dict[str, Any]) -> str:
    return f"{source}.{tool}:{json.dumps(args, sort_keys=True, default=str)}"


class ReplayConnector(Connector):
    """Serves recorded results; a call that was not recorded is an error the agent sees."""

    def __init__(self, name: str, description: str, tools: list[ToolSpec], calls: dict[str, Any]) -> None:
        super().__init__(name, description)
        self._tools = tools
        self._calls = calls
        self.misses: list[str] = []

    async def list_tools(self) -> list[ToolSpec]:
        return self._tools

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        key = call_key(self.name, tool, args)
        if key in self._calls:
            return self._calls[key]
        self.misses.append(key)
        recorded = sorted(k.split(":", 1)[1] for k in self._calls if k.startswith(f"{self.name}.{tool}:"))
        hint = f" Recorded calls of this tool used args: {', '.join(recorded[:10])}" if recorded else ""
        raise ConnectorError(
            f"No recorded data for {self.name}.{tool}({json.dumps(args)}) in this snapshot.{hint}"
        )


@dataclass
class OpenConnector:
    connector: Connector
    tools: list[ToolSpec]
    policy: dict[str, str] = field(default_factory=dict)


@dataclass
class ConnectorSet:
    """All connectors opened for one agent run. Use as an async context manager.

    Records every successful call (``calls``) so the run can be replayed later.
    """

    rows: list[ConnectorRow]
    replay: dict[str, Any] | None = None
    """A snapshot ``{catalog, calls}`` to serve instead of the live sources."""
    connectors: dict[str, OpenConnector] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    _stack: AsyncExitStack = field(default_factory=AsyncExitStack)

    async def __aenter__(self) -> ConnectorSet:
        if self.replay is not None:
            self._open_replay(self.replay)
            return self
        for row in self.rows:
            try:
                c = build_connector(row)
                await self._stack.enter_async_context(c)
                tools = await c.list_tools()
                self.connectors[row.name] = OpenConnector(c, tools, dict(row.tool_policy or {}))
            except Exception as e:
                # One broken source must not take the whole run down: the agent is told.
                self.errors[row.name] = str(e)
        return self

    def _open_replay(self, snapshot: dict[str, Any]) -> None:
        recorded: dict[str, Any] = {
            call_key(c["source"], c["tool"], c.get("args") or {}): c.get("result")
            for c in snapshot.get("calls", [])
        }
        policies = {r.name: dict(r.tool_policy or {}) for r in self.rows}
        for name, entry in (snapshot.get("catalog") or {}).items():
            tools = [
                ToolSpec(t["name"], t.get("description", ""), t.get("parameters") or {})
                for t in entry["tools"]
            ]
            conn = ReplayConnector(name, entry.get("description", ""), tools, recorded)
            self.connectors[name] = OpenConnector(conn, tools, policies.get(name, {}))

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    def catalog(self) -> dict[str, Any]:
        return {
            name: {
                "description": oc.connector.description,
                "tools": [
                    {"name": t.name, "description": t.description, "parameters": t.parameters}
                    for t in oc.tools
                ],
            }
            for name, oc in self.connectors.items()
        }

    def visible_tools(self, name: str) -> list[ToolSpec]:
        oc = self.connectors[name]
        return [t for t in oc.tools if oc.policy.get(t.name, "allow") != "block"]

    def replay_misses(self) -> list[str]:
        return [
            m
            for oc in self.connectors.values()
            if isinstance(oc.connector, ReplayConnector)
            for m in oc.connector.misses
        ]

    async def call(self, source: str, tool: str, args: dict[str, Any], *, approved: bool = False) -> Any:
        oc = self.connectors.get(source)
        if oc is None:
            raise ConnectorError(
                f"Unknown or unavailable source {source!r}. Available: {sorted(self.connectors)}"
            )
        if tool not in {t.name for t in oc.tools}:
            raise ConnectorError(
                f"Source {source!r} has no tool {tool!r}. Tools: {[t.name for t in oc.tools]}"
            )
        policy = oc.policy.get(tool, "allow")
        if policy == "block":
            raise ConnectorError(f"{source}.{tool} is blocked by the source's tool policy.")
        if policy == "ask" and not approved:
            raise ApprovalRequired(source, tool, args)
        result = await oc.connector.call(tool, args)
        self.calls.append({"source": source, "tool": tool, "args": args, "result": result})
        return result
