"""Code mode: let the agent write a Python snippet that calls many tools at once.

Instead of one model round trip per tool call, the agent writes code that fans out over
customers / sources (``asyncio.gather``), filters and aggregates, and returns only what matters.
The code runs in Monty, a sandboxed Python interpreter in a separate worker process: it has no
filesystem / network access, only the connector functions we expose.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any, Self

from pydantic_monty import (
    AsyncMonty,
    AsyncMontySession,
    CollectString,
    ExternalModule,
    MontyCrashedError,
    MontyError,
    MontyRuntimeError,
    MontySyntaxError,
)

from ..connectors.base import python_signature
from ..connectors.registry import ConnectorSet
from .trace import Recorder, preview

MAX_HOST_CALLS = 400


def code_mode_api_doc(connectors: ConnectorSet) -> str:
    """The function catalogue shown to the model in its instructions."""
    lines = []
    for name, oc in sorted(connectors.connectors.items()):
        desc = oc.connector.description
        lines.append(f"# module `{name}`{' — ' + desc if desc else ''}")
        for t in oc.tools:
            doc = (t.description or "").strip().splitlines()
            lines.append(f"await {name}.{python_signature(t)}" + (f"  # {doc[0]}" if doc else ""))
        lines.append("")
    return "\n".join(lines).strip()


class CodeSandbox:
    """One Monty session per agent run; variables persist between ``run_code`` calls."""

    def __init__(
        self,
        pool: AsyncMonty,
        connectors: ConnectorSet,
        recorder: Recorder,
        *,
        timeout_s: float = 60.0,
        max_output_chars: int = 20_000,
    ) -> None:
        self._pool = pool
        self._connectors = connectors
        self._recorder = recorder
        self._timeout_s = timeout_s
        self._max_output = max_output_chars
        self._session: AsyncMontySession | None = None
        self._calls = 0

    def _host_fn(self, source: str, tool: str) -> Callable[..., Awaitable[Any]]:
        async def fn(*args: Any, **kwargs: Any) -> Any:
            if args:
                raise TypeError(f"{source}.{tool}() takes keyword arguments only")
            self._calls += 1
            if self._calls > MAX_HOST_CALLS:
                raise RuntimeError("Too many tool calls in one code execution")
            with self._recorder.timed("tool", f"{source}.{tool}", args=kwargs) as res:
                result = await self._connectors.call(source, tool, kwargs)
                res["result_preview"] = preview(result, 400)
            return result

        return fn

    def _modules(self) -> dict[str, ExternalModule]:
        return {
            name: ExternalModule({t.name: self._host_fn(name, t.name) for t in oc.tools})
            for name, oc in self._connectors.connectors.items()
        }

    async def _ensure_session(self) -> AsyncMontySession:
        if self._session is None:
            session = self._pool.checkout(
                script_name="analysis.py",
                external_modules=self._modules(),
                limits={
                    "max_feed_duration_secs": self._timeout_s,
                    "max_memory": 512 * 1024 * 1024,
                    "max_suspensions": MAX_HOST_CALLS * 2,
                },
            )
            self._session = await session.__aenter__()
        return self._session

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self._close()

    async def _close(self) -> None:
        if self._session is not None:
            session, self._session = self._session, None
            with contextlib.suppress(MontyError):
                await session.__aexit__(None, None, None)

    async def run(self, code: str) -> str:
        """Execute ``code`` and return a textual result for the model."""
        self._calls = 0
        with self._recorder.timed("code", "Run analysis code", code=code) as res:
            out = CollectString(max_bytes=self._max_output * 4)
            try:
                session = await self._ensure_session()
                value = await asyncio.wait_for(
                    session.feed_run(code, print_callback=out), timeout=self._timeout_s + 10
                )
            except (MontyRuntimeError, MontySyntaxError) as e:
                res["_failed"] = True
                res["error"] = e.display()
                return _fmt(out.output, None, e.display(), self._max_output)
            except (MontyCrashedError, TimeoutError) as e:
                await self._close()  # session is lost; next call gets a fresh one
                res["_failed"] = True
                res["error"] = f"Execution aborted: {e}"
                return _fmt(out.output, None, f"Execution aborted (timeout or crash): {e}", self._max_output)
            except MontyError as e:
                res["_failed"] = True
                res["error"] = str(e)
                return _fmt(out.output, None, str(e), self._max_output)
            res["stdout"] = out.output[:2000]
            res["result_preview"] = preview(value, 1500)
            return _fmt(out.output, value, None, self._max_output)


def _fmt(stdout: str, value: Any, error: str | None, limit: int) -> str:
    parts = []
    if stdout.strip():
        parts.append("stdout:\n" + _clip(stdout, limit // 2))
    if error:
        parts.append("error:\n" + error)
    elif value is not None:
        parts.append("result:\n" + preview(value, limit))
    return "\n\n".join(parts) or "(no output — end the snippet with an expression to return a value)"


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… (+{len(text) - limit} chars)"
