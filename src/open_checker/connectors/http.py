"""Generic REST connector: declare endpoints once, agents call them as tools.

Config shape::

    {
      "base_url": "https://api.example.com",
      "headers": {"Authorization": "Bearer ${EXAMPLE_TOKEN}"},
      "endpoints": [
        {
          "name": "get_account",
          "method": "GET",
          "path": "/accounts/{account_id}",
          "description": "Fetch one account",
          "params": {"account_id": {"type": "string", "description": "...", "required": true}}
        }
      ]
    }

Params used in ``{...}`` placeholders go into the path, the rest become query params for
GET/DELETE and a JSON body otherwise.
"""

from __future__ import annotations

import re
from types import TracebackType
from typing import Any, Self

import httpx

from .base import Connector, ConnectorError, ToolSpec, interpolate_env


class HTTPConnector(Connector):
    def __init__(
        self,
        name: str,
        description: str = "",
        *,
        config: dict[str, Any],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(name, description)
        self._transport = transport
        cfg = interpolate_env(config)
        if not cfg.get("base_url"):
            raise ConnectorError("HTTP connector needs a 'base_url'")
        self._base_url: str = cfg["base_url"]
        self._headers: dict[str, str] = cfg.get("headers") or {}
        self._endpoints: dict[str, dict[str, Any]] = {e["name"]: e for e in cfg.get("endpoints") or []}
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> Self:
        self._client = httpx.AsyncClient(
            base_url=self._base_url, headers=self._headers, timeout=30, transport=self._transport
        )
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._client:
            await self._client.aclose()

    async def list_tools(self) -> list[ToolSpec]:
        specs = []
        for ep in self._endpoints.values():
            params: dict[str, Any] = ep.get("params") or {}
            schema = {
                "type": "object",
                "properties": {
                    k: {kk: vv for kk, vv in v.items() if kk != "required"} for k, v in params.items()
                },
                "required": [k for k, v in params.items() if v.get("required")],
            }
            desc = ep.get("description") or f"{ep.get('method', 'GET')} {ep['path']}"
            specs.append(ToolSpec(ep["name"], desc, schema))
        return specs

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        if self._client is None:
            raise ConnectorError("Connector used outside of its context")
        ep = self._endpoints.get(tool)
        if ep is None:
            raise ConnectorError(f"Unknown endpoint {self.name}.{tool}")
        method = str(ep.get("method", "GET")).upper()
        path_params = set(re.findall(r"{(\w+)}", ep["path"]))
        missing = path_params - args.keys()
        if missing:
            raise ConnectorError(f"Missing path params for {tool}: {sorted(missing)}")
        path = ep["path"].format(**{k: args[k] for k in path_params})
        rest = {k: v for k, v in args.items() if k not in path_params}
        try:
            if method in ("GET", "DELETE"):
                resp = await self._client.request(method, path, params=rest)
            else:
                resp = await self._client.request(method, path, json=rest)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise ConnectorError(f"{self.name}.{tool} failed: {e}") from e
        if "json" in resp.headers.get("content-type", ""):
            return resp.json()
        return resp.text
