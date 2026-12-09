"""What an agent run produces.

By default a **document**: markdown, in which the agent can embed live **panels** (a query or
inline data plus a visualization) as fenced blocks::

    ```panel
    title: Daily active users
    viz: timeseries
    query: {source: warehouse, tool: daily_usage, args: {account_id: copperleaf}}
    ```

Opt-in per agent: **findings** (tracked across runs) and **data** matching a JSON schema.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, Field, ValidationError, WithJsonSchema, create_model

from .knowledge.defs import OutputSpec, PanelSpec

_PANEL_RE = re.compile(r"```panel[ \t]*\n(.*?)\n```", re.S)


class Evidence(BaseModel):
    source: str = Field(description="Where this comes from, e.g. a source name or dashboard panel.")
    detail: str = Field(description="The concrete observation, with numbers.")


class FindingOut(BaseModel):
    key: str = Field(
        description="Stable id for the underlying issue, e.g. 'copperleaf:churn-risk'. Reuse the key of a "
        "previously reported finding when it is the same issue, so it is tracked as ongoing."
    )
    title: str
    summary: str = Field(description="One or two sentences: what is going on and why it matters.")
    labels: list[str] = Field(
        default_factory=list,
        description="Free-form labels such as a priority ('critical', 'high', 'low') or a category, as your "
        "instructions define them.",
    )
    entity: str | None = Field(default=None, description="The customer / service / feature it is about.")
    evidence: list[Evidence] = Field(default_factory=list)
    action: str | None = Field(default=None, description="The recommended next step, and who should take it.")
    confidence: float | None = Field(default=None, ge=0, le=1)


class PanelProblem(ValueError):
    pass


def extract_panels(document: str) -> list[PanelSpec]:
    """Parse the ```panel blocks of a document, in order. Raises :class:`PanelProblem`."""
    panels = []
    for i, m in enumerate(_PANEL_RE.finditer(document), start=1):
        try:
            data = yaml.safe_load(m.group(1))
            panels.append(PanelSpec.model_validate(data))
        except (yaml.YAMLError, ValidationError) as e:
            raise PanelProblem(f"Panel #{i} is invalid: {e}") from e
    return panels


DOCUMENT_HELP = (
    "The output itself, in markdown, written for the reader your instructions describe. Embed panels "
    "(visualizations of data) as fenced ```panel blocks containing YAML: title, viz (timeseries | bar | stat "
    "| table | status | text), and either query ({source, tool, args} or {code}) or inline data, plus "
    "optional options (unit, decimals, thresholds, highlight_from, ...)."
)


def output_model(spec: OutputSpec) -> type[BaseModel]:
    fields: dict[str, Any] = {"document": (str, Field(description=DOCUMENT_HELP))}
    if spec.findings:
        fields["findings"] = (
            list[FindingOut],
            Field(
                default_factory=list,
                description="Things that need attention, most important first. Empty when nothing does.",
            ),
        )
    if spec.schema_ is not None:
        fields["data"] = (
            Annotated[dict[str, Any], WithJsonSchema(spec.schema_)],
            Field(description="Structured data in the shape your instructions require."),
        )
    model: type[BaseModel] = create_model("AgentOutput", **fields)
    return model


def missing_required(schema: dict[str, Any], data: dict[str, Any]) -> list[str]:
    """Shallow check of required keys (full JSON-schema validation is out of scope)."""
    return [k for k in schema.get("required", []) if k not in data]
