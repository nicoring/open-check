"""Step recording for runs and conversations (what the agent did, and how long it took)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


def preview(value: Any, limit: int = 2_000) -> str:
    """Compact JSON-ish preview of a value for traces and tool results."""
    try:
        text = json.dumps(value, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        text = repr(value)
    if len(text) > limit:
        return text[:limit] + f"… (+{len(text) - limit} chars)"
    return text


@dataclass
class Step:
    type: str
    title: str
    data: dict[str, Any] = field(default_factory=dict)
    duration_ms: int | None = None
    ok: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "title": self.title,
            "data": self.data,
            "duration_ms": self.duration_ms,
            "ok": self.ok,
        }


class Recorder:
    """Collects steps; ``sink`` (optional) persists each one as it happens (live progress)."""

    def __init__(self, sink: Callable[[Step], None] | None = None) -> None:
        self.steps: list[Step] = []
        self._sink = sink

    def add(self, step: Step) -> None:
        self.steps.append(step)
        if self._sink:
            self._sink(step)

    def note(self, title: str, **data: Any) -> None:
        self.add(Step("note", title, data))

    @contextmanager
    def timed(self, type_: str, title: str, **data: Any) -> Generator[dict[str, Any]]:
        """Record a step with its duration. Yields a dict the caller can add result data to."""
        extra: dict[str, Any] = {}
        start = time.perf_counter()
        ok = True
        try:
            yield extra
        except BaseException as e:
            ok = False
            extra.setdefault("error", str(e))
            raise
        finally:
            if extra.pop("_failed", False):
                ok = False
            self.add(
                Step(
                    type_,
                    title,
                    {**data, **extra},
                    duration_ms=round((time.perf_counter() - start) * 1000),
                    ok=ok,
                )
            )
