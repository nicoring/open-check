"""MCP connector: any MCP server (streamable HTTP / SSE URL, or a local stdio command)."""

from __future__ import annotations

from types import TracebackType
from typing import Any, Self

from fastmcp import Client, FastMCP
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport
from pydantic_ai.mcp import MCPToolset

from .base import Connector, ConnectorError, ToolSpec, interpolate_env


class MCPConnector(Connector):
    def __init__(
        self,
        name: str,
        description: str = "",
        *,
        config: dict[str, Any] | None = None,
        server: FastMCP | None = None,
    ) -> None:
        super().__init__(name, description)
        self._toolset = MCPToolset(self._client(config or {}, server), tool_error_behavior="error")
        self._tools: list[ToolSpec] | None = None

    @staticmethod
    def _client(config: dict[str, Any], server: FastMCP | None) -> Client[Any]:
        if server is not None:
            return Client(server)
        cfg = interpolate_env(config)
        if url := cfg.get("url"):
            return Client(StreamableHttpTransport(url, headers=cfg.get("headers") or {}))
        if command := cfg.get("command"):
            return Client(
                StdioTransport(command=command, args=list(cfg.get("args") or []), env=cfg.get("env"))
            )
        raise ConnectorError("MCP connector needs either 'url' or 'command' in its config")

    async def __aenter__(self) -> Self:
        try:
            await self._toolset.__aenter__()
        except Exception as e:  # connection problems should be readable for the user
            raise ConnectorError(f"Could not connect to MCP server '{self.name}': {e}") from e
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self._toolset.__aexit__(exc_type, exc, tb)

    async def list_tools(self) -> list[ToolSpec]:
        if self._tools is None:
            tools = await self._toolset.list_tools()
            self._tools = [ToolSpec(t.name, t.description or "", dict(t.input_schema or {})) for t in tools]
        return self._tools

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        try:
            return await self._toolset.direct_call_tool(tool, args)
        except Exception as e:
            raise ConnectorError(f"{self.name}.{tool} failed: {e}") from e
