"""Data frames: the one data shape every visualization, check and agent can read.

Like Grafana, any query result is normalized into one or more frames: a name plus typed,
equally long columns ("fields"). That decouples where data comes from (MCP, REST, code mode)
from how it is shown (time series, bars, stat, table, status grid).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

FieldType = Literal["time", "number", "string", "boolean", "other"]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
MAX_ROWS = 5_000


class FrameField(BaseModel):
    name: str
    type: FieldType = "other"
    values: list[Any] = Field(default_factory=list)


class Frame(BaseModel):
    name: str = ""
    fields: list[FrameField] = Field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.fields[0].values) if self.fields else 0

    def field(self, name: str) -> FrameField | None:
        return next((f for f in self.fields if f.name == name), None)


def _infer_type(values: list[Any]) -> FieldType:
    present = [v for v in values if v is not None]
    if not present:
        return "other"
    if all(isinstance(v, bool) for v in present):
        return "boolean"
    if all(isinstance(v, int | float) and not isinstance(v, bool) for v in present):
        return "number"
    if all(isinstance(v, str) for v in present):
        return "time" if all(_DATE_RE.match(v) for v in present) else "string"
    return "other"


def _cell(v: Any) -> Any:
    if v is None or isinstance(v, str | int | float | bool):
        return v
    return str(v) if not isinstance(v, dict | list) else v


def _from_records(name: str, rows: list[dict[str, Any]]) -> Frame:
    rows = rows[:MAX_ROWS]
    keys: list[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    fields = []
    for k in keys:
        vals = [_cell(r.get(k)) for r in rows]
        fields.append(FrameField(name=k, type=_infer_type(vals), values=vals))
    return Frame(name=name, fields=fields)


def _is_frame(v: Any) -> bool:
    return (
        isinstance(v, dict)
        and isinstance(v.get("fields"), list)
        and all(isinstance(f, dict) and "name" in f and "values" in f for f in v["fields"])
    )


def to_frames(value: Any, name: str = "result") -> list[Frame]:
    """Normalize any JSON-like result into frames.

    - a frame (``{name, fields}``) or a list of frames: used as is
    - a list of objects: one row per object
    - an object of equally long lists: one column per key
    - an object containing lists of objects (e.g. ``{"accounts": [...]}``): one frame per list, after a
      one-row frame of its other fields (if any)
    - an object of scalars: a single row
    - a list of scalars / a scalar: a single column
    """
    if _is_frame(value):
        f = Frame.model_validate(value)
        for fld in f.fields:
            if fld.type == "other":
                fld.type = _infer_type(fld.values)
        return [f]
    if isinstance(value, list):
        if value and all(_is_frame(v) for v in value):
            return [fr for v in value for fr in to_frames(v)]
        if all(isinstance(v, dict) for v in value):
            return [_from_records(name, value)]
        vals = [_cell(v) for v in value[:MAX_ROWS]]
        return [Frame(name=name, fields=[FrameField(name="value", type=_infer_type(vals), values=vals)])]
    if isinstance(value, dict):
        list_of_records = {
            k: v
            for k, v in value.items()
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
        }
        if list_of_records:
            rest = {k: v for k, v in value.items() if k not in list_of_records}
            head = [_from_records(name, [rest])] if rest else []
            return head + [_from_records(k, v) for k, v in list_of_records.items()]
        lists = {k: v for k, v in value.items() if isinstance(v, list)}
        if lists and len(lists) == len(value) and len({len(v) for v in lists.values()}) == 1:
            return [
                Frame(
                    name=name,
                    fields=[
                        FrameField(name=k, type=_infer_type(v), values=[_cell(x) for x in v[:MAX_ROWS]])
                        for k, v in lists.items()
                    ],
                )
            ]
        return [_from_records(name, [value])]
    return [
        Frame(name=name, fields=[FrameField(name="value", type=_infer_type([value]), values=[_cell(value)])])
    ]


def frames_json(frames: list[Frame]) -> list[dict[str, Any]]:
    return [f.model_dump(mode="json") for f in frames]


def summarize(frames: list[Frame], max_rows: int = 30) -> str:
    """Compact text rendering of frames for an agent (CSV-like, truncated)."""
    out = []
    for f in frames:
        out.append(f"frame {f.name!r} ({f.length} rows)")
        if not f.fields:
            continue
        out.append(",".join(fl.name for fl in f.fields))
        for i in range(min(f.length, max_rows)):
            out.append(",".join(_txt(fl.values[i]) if i < len(fl.values) else "" for fl in f.fields))
        if f.length > max_rows:
            out.append(f"… {f.length - max_rows} more rows")
    return "\n".join(out)


def _txt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.4g}"
    s = str(v)
    return f'"{s}"' if "," in s else s
