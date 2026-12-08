"""Build live connectors from their stored configuration."""

from __future__ import annotations

from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from ..models import Connector as ConnectorRow
from .base import Connector, ConnectorError, ToolSpec
from .http import HTTPConnector
from .mcp import MCPConnector

CONNECTOR_KINDS = ("mcp", "http", "demo")


def build_connector(row: ConnectorRow) -> Connector:
    if row.kind == "mcp":
        return MCPConnector(row.name, row.description, config=row.config)
    if row.kind == "http":
        return HTTPConnector(row.name, row.description, config=row.config)
    if row.kind == "demo":
        from ..demo.servers import build_server

        return MCPConnector(row.name, row.description, server=build_server(row.config["source"]))
    raise ConnectorError(f"Unknown connector kind {row.kind!r}")


@dataclass
class OpenConnector:
    connector: Connector
    tools: list[ToolSpec]


@dataclass
class ConnectorSet:
    """All connectors opened for one agent run. Use as an async context manager."""

    rows: list[ConnectorRow]
    connectors: dict[str, OpenConnector] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    _stack: AsyncExitStack = field(default_factory=AsyncExitStack)

    async def __aenter__(self) -> ConnectorSet:
        for row in self.rows:
            try:
                c = build_connector(row)
                await self._stack.enter_async_context(c)
                tools = await c.list_tools()
                self.connectors[row.name] = OpenConnector(c, tools)
            except Exception as e:
                # One broken source must not take the whole check down: the agent is told.
                self.errors[row.name] = str(e)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    async def call(self, source: str, tool: str, args: dict[str, Any]) -> Any:
        oc = self.connectors.get(source)
        if oc is None:
            raise ConnectorError(
                f"Unknown or unavailable source {source!r}. Available: {sorted(self.connectors)}"
            )
        if tool not in {t.name for t in oc.tools}:
            raise ConnectorError(
                f"Source {source!r} has no tool {tool!r}. Tools: {[t.name for t in oc.tools]}"
            )
        return await oc.connector.call(tool, args)
