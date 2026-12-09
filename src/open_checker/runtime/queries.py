"""Queries, panels and dashboards: the same building blocks for people and agents.

A query (tool call, code snippet or saved query) returns frames; a panel is a query plus a
visualization; a dashboard is panels plus variables. People render dashboards in the UI,
agents run them as checklists (``run_dashboard``) and embed panels in their documents.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic_monty import AsyncMonty

from ..connectors.registry import ApprovalRequired, ConnectorSet
from ..frames import Frame, frames_json, to_frames
from ..knowledge.defs import DashboardDef, PanelSpec, QuerySpec, VariableSpec
from ..knowledge.store import Store
from .codemode import CodeError, CodeSandbox
from .trace import Recorder

_VAR_RE = re.compile(r"\$\{([a-z_][a-z0-9_]*)\}")


class QueryError(RuntimeError):
    pass


def interpolate(value: Any, variables: dict[str, Any]) -> Any:
    """Replace ``${name}`` in strings, recursively. ``"${name}"`` alone keeps the value's type."""
    if isinstance(value, str):
        whole = _VAR_RE.fullmatch(value)
        if whole and whole.group(1) in variables:
            return variables[whole.group(1)]
        return _VAR_RE.sub(lambda m: str(variables.get(m.group(1), m.group(0))), value)
    if isinstance(value, dict):
        return {k: interpolate(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate(v, variables) for v in value]
    return value


def _py_literal(v: Any) -> str:
    return repr(json.loads(json.dumps(v, default=str)))


@dataclass
class QueryContext:
    """Everything needed to run queries: open sources, the workspace and a sandbox for code."""

    connectors: ConnectorSet
    store: Store
    pool: AsyncMonty
    recorder: Recorder = field(default_factory=Recorder)
    timeout_s: float = 60.0
    _sandbox: CodeSandbox | None = None

    async def close(self) -> None:
        if self._sandbox is not None:
            await self._sandbox.__aexit__(None, None, None)
            self._sandbox = None

    async def run(
        self, query: QuerySpec, variables: dict[str, Any] | None = None, depth: int = 0
    ) -> list[Frame]:
        variables = variables or {}
        if depth > 3:
            raise QueryError("Saved queries reference each other too deeply")
        if query.ref:
            try:
                saved = self.store.saved_query(query.ref)
            except (KeyError, ValueError) as e:
                raise QueryError(str(e)) from e
            params = {**variables, **interpolate(query.args, variables)}
            return await self.run(saved.query, params, depth + 1)
        if query.code:
            if self._sandbox is None:
                self._sandbox = CodeSandbox(
                    self.pool, self.connectors, self.recorder, timeout_s=self.timeout_s
                )
            prelude = "".join(f"{k} = {_py_literal(v)}\n" for k, v in variables.items())
            try:
                value, _ = await self._sandbox.evaluate(prelude + query.code)
            except CodeError as e:
                raise QueryError(e.args[0]) from e
            return to_frames(value)
        assert query.source and query.tool
        args = interpolate(query.args, variables)
        try:
            result = await self.connectors.call(query.source, query.tool, args)
        except ApprovalRequired as e:
            raise QueryError(f"{e.source}.{e.tool} needs approval and can't be used in a query") from e
        except Exception as e:
            raise QueryError(str(e)) from e
        return to_frames(result, name=query.tool)

    async def variable_options(self, var: VariableSpec, variables: dict[str, Any]) -> list[dict[str, Any]]:
        if var.values is not None:
            return [{"value": v, "text": str(v)} for v in var.values]
        assert var.query is not None
        frames = await self.run(var.query, variables)
        if not frames or not frames[0].fields:
            return []
        f = frames[0]
        vf = f.field(var.value_field) if var.value_field else f.fields[0]
        tf = f.field(var.text_field) if var.text_field else None
        if vf is None:
            raise QueryError(
                f"Variable {var.name}: no field {var.value_field!r} in {[x.name for x in f.fields]}"
            )
        return [
            {"value": v, "text": str(tf.values[i]) if tf is not None else str(v)}
            for i, v in enumerate(vf.values)
        ]

    async def panel(self, spec: PanelSpec, variables: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "spec": spec.model_dump(mode="json", exclude_none=True),
            "frames": [],
            "error": None,
        }
        try:
            if spec.query is not None:
                out["frames"] = frames_json(await self.run(spec.query, variables))
            elif spec.data is not None:
                out["frames"] = frames_json(to_frames(spec.data))
        except QueryError as e:
            out["error"] = str(e)
        return out

    async def dashboard(self, dash: DashboardDef, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """Resolve variables (defaulting to the first option) and run every panel."""
        values = dict(values or {})
        resolved: dict[str, Any] = {}
        variables = []
        for var in dash.variables:
            try:
                options = await self.variable_options(var, resolved)
                error = None
            except QueryError as e:
                options, error = [], str(e)
            chosen = values.get(var.name, var.default)
            if chosen is None and options:
                chosen = options[0]["value"]
            elif options and chosen not in [o["value"] for o in options]:
                # values from URLs are strings; match them to typed options
                chosen = next((o["value"] for o in options if str(o["value"]) == str(chosen)), chosen)
            resolved[var.name] = chosen
            variables.append(
                {
                    "name": var.name,
                    "label": var.label or var.name,
                    "options": options,
                    "value": chosen,
                    "error": error,
                }
            )
        panels = [await self.panel(p, resolved) for p in dash.panels]
        return {"variables": variables, "panels": panels}
