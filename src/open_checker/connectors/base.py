"""Vendor-agnostic data source abstraction.

Every system an agent can look at (warehouse, product analytics, support desk, tracing, ...)
is a :class:`Connector` exposing a list of tools. The runtime does not care whether the tools
come from an MCP server or a REST API — agents see one uniform catalogue.
"""

from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Self


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})


class ConnectorError(RuntimeError):
    pass


class Connector(ABC):
    def __init__(self, name: str, description: str = "") -> None:
        self.name = name
        self.description = description

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None

    @abstractmethod
    async def list_tools(self) -> list[ToolSpec]: ...

    @abstractmethod
    async def call(self, tool: str, args: dict[str, Any]) -> Any: ...


_ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")


def interpolate_env(value: Any) -> Any:
    """Replace ``${VAR}`` placeholders with environment variables, recursively.

    Lets users keep secrets (API tokens) in the environment instead of the database.
    """
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: interpolate_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate_env(v) for v in value]
    return value


def python_signature(spec: ToolSpec) -> str:
    """Render a tool as a Python-ish signature for code-mode instructions."""
    props: dict[str, Any] = spec.parameters.get("properties", {}) or {}
    required = set(spec.parameters.get("required", []) or [])
    type_map = {
        "string": "str",
        "integer": "int",
        "number": "float",
        "boolean": "bool",
        "array": "list",
        "object": "dict",
    }
    params = []
    for pname, schema in props.items():
        t = schema.get("type") if isinstance(schema, dict) else None
        py = type_map.get(t, "Any") if isinstance(t, str) else "Any"
        if pname in required:
            params.append(f"{pname}: {py}")
        else:
            default = schema.get("default") if isinstance(schema, dict) else None
            params.append(f"{pname}: {py} = {default!r}")
    return f"{spec.name}({', '.join(params)})"
