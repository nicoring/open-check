"""Typed definitions stored as files in a project's workspace.

Everything that shapes behavior is a readable, editable, versioned file:

============  ==========================  =============================================
kind          location                    format
============  ==========================  =============================================
fact          anything else (``*.md``)    markdown: what we know
playbook      ``playbooks/*.md``          markdown: how to do something (a skill)
rule          ``rules/*.md``              front matter (scope, expiry) + one binding rule
agent         ``agents/<slug>.md``        front matter (config) + instructions
dashboard     ``dashboards/*.yaml``       variables + panels (query + visualization)
query         ``queries/*.yaml``          a saved, parameterized query
eval          ``evals/<agent>/*.yaml``    a test case: input + expectations
============  ==========================  =============================================
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

Kind = Literal["fact", "playbook", "rule", "agent", "dashboard", "query", "eval"]

_KIND_DIRS: dict[str, Kind] = {
    "playbooks": "playbook",
    "rules": "rule",
    "agents": "agent",
    "dashboards": "dashboard",
    "queries": "query",
    "evals": "eval",
}
KIND_DIRS: dict[Kind, str] = {v: k for k, v in _KIND_DIRS.items()}
KIND_DIRS["fact"] = ""


def kind_of(path: str) -> Kind:
    top = path.split("/", 1)[0] if "/" in path else ""
    return _KIND_DIRS.get(top, "fact")


def slug_of(path: str) -> str:
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


class DefinitionError(ValueError):
    pass


# --------------------------------------------------------------------------- front matter

_FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise DefinitionError(f"Invalid front matter: {e}") from e
    if not isinstance(meta, dict):
        raise DefinitionError("Front matter must be a mapping")
    return meta, text[m.end() :]


def join_front_matter(meta: dict[str, Any], body: str) -> str:
    fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{fm}\n---\n\n{body.strip()}\n"


def title_of(path: str, body: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return slug_of(path).replace("-", " ").replace("_", " ").capitalize()


def summary_of(body: str, limit: int = 200) -> str:
    """First paragraph after the title, for indexes."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.strip().startswith("#")]
    text = re.sub(r"\s+", " ", paras[0]) if paras else ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- shared pieces


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuerySpec(_Strict):
    """Where data comes from: a tool call, a code-mode script, or a saved query.

    String values may contain ``${variable}`` placeholders (dashboard variables / query params).
    """

    source: str | None = None
    tool: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    code: str | None = None
    ref: str | None = None
    """Path of a saved query, e.g. ``queries/usage.yaml``."""

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        kinds = [bool(self.source or self.tool), bool(self.code), bool(self.ref)]
        if sum(kinds) != 1:
            raise ValueError("a query needs exactly one of: source+tool, code, ref")
        if (self.source or self.tool) and not (self.source and self.tool):
            raise ValueError("a tool query needs both source and tool")
        return self


Viz = Literal["timeseries", "bar", "stat", "table", "status", "text"]


class PanelSpec(_Strict):
    title: str = ""
    description: str = ""
    viz: Viz = "table"
    query: QuerySpec | None = None
    data: Any = None
    """Inline data (any JSON that converts to frames), e.g. computed by the agent."""
    options: dict[str, Any] = Field(default_factory=dict)
    """unit, decimals, thresholds [{value, status}], fields, reduce, highlight_from, series_by,
    status_field, note_field, content (text panels)."""
    width: Literal["full", "half", "third"] = "half"

    @model_validator(mode="after")
    def _has_data(self) -> Self:
        if self.viz != "text" and self.query is None and self.data is None:
            raise ValueError("a panel needs a query or inline data")
        return self


# --------------------------------------------------------------------------- agents

ToolGroup = Literal["sources", "code", "knowledge", "dashboards", "workspace", "agents", "setup"]
ALL_TOOL_GROUPS: tuple[ToolGroup, ...] = ("sources", "code", "knowledge", "dashboards", "workspace", "agents")
DEFAULT_TOOLS: tuple[ToolGroup, ...] = ("sources", "code", "knowledge")
Autonomy = Literal["suggest", "auto_if_evals", "auto"]


class Trigger(_Strict):
    type: Literal["schedule", "webhook", "agent"]
    cron: str | None = None
    agent: str | None = None
    """For ``agent`` triggers: run after this agent succeeds."""
    when: str | None = None
    """For ``agent`` triggers: only if a finding has this label (otherwise always)."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.type == "schedule" and not self.cron:
            raise ValueError("a schedule trigger needs `cron`")
        if self.type == "agent" and not self.agent:
            raise ValueError("an agent trigger needs `agent`")
        return self


class OutputSpec(_Strict):
    findings: bool = False
    """Report trackable findings (new / ongoing / resolved across runs, with feedback)."""
    schema_: dict[str, Any] | None = Field(default=None, alias="schema")
    """Optional JSON schema for structured data next to the document."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Limits(_Strict):
    requests: int = Field(default=40, ge=1, le=500)
    tool_calls: int = Field(default=120, ge=1, le=2000)
    minutes: float = Field(default=15, gt=0, le=180)


class Policy(_Strict):
    """What the agent may change without asking. ``auto_if_evals``: applied when evals don't regress.

    The agent's goal is never changed without a human: proposals that touch it always wait for review.
    """

    approach: Autonomy = "suggest"
    """The learned, step-by-step ``## Approach`` section of the agent's own file."""
    facts: Autonomy = "suggest"
    rules: Autonomy = "suggest"
    playbooks: Autonomy = "suggest"
    instructions: Autonomy = "suggest"
    """Anything else in the agent's own file: notes and settings (never the goal)."""
    dashboards: Autonomy = "suggest"
    snippets: Autonomy = "auto"
    """Saved code snippets and queries (``queries/*.yaml``): working code the agent reuses."""
    evals: Autonomy = "suggest"


class Learning(_Strict):
    """How the agent reflects on its own work ("dreaming")."""

    reflect: str | None = None
    """UTC cron for scheduled reflection, e.g. ``0 5 * * 1``; omit to reflect only on demand."""
    lookback_days: int = Field(default=14, ge=1, le=90)
    """How far back the first reflection looks; later ones look at what happened since the last."""


class AgentDef(_Strict):
    slug: str = ""
    path: str = ""
    name: str
    description: str = ""
    preset: str | None = None
    sources: list[str] = Field(default_factory=list)
    """Connector names; empty means all sources of the project."""
    skills: list[str] = Field(default_factory=list)
    """Playbook paths loaded into the instructions up front (others can be read on demand)."""
    tools: list[ToolGroup] = Field(default_factory=lambda: list(DEFAULT_TOOLS))
    model: str | None = None
    triggers: list[Trigger] = Field(default_factory=list)
    output: OutputSpec = Field(default_factory=OutputSpec)
    limits: Limits = Field(default_factory=Limits)
    policy: Policy = Field(default_factory=Policy)
    learning: Learning = Field(default_factory=Learning)
    enabled: bool = True
    goal: str = ""
    """``## Goal``: what the person behind this agent cares about. Owned by humans."""
    approach: str = ""
    """``## Approach``: how the agent goes about it, step by step. Learned and improved by the agent."""
    instructions: str = ""
    """Everything else in the body (notes, background)."""

    @field_validator("skills")
    @classmethod
    def _skills(cls, v: list[str]) -> list[str]:
        return [s if s.endswith(".md") else s + ".md" for s in v]

    @property
    def schedule(self) -> str | None:
        return next((t.cron for t in self.triggers if t.type == "schedule"), None)

    def to_file(self) -> str:
        meta = self.model_dump(
            mode="json", by_alias=True, exclude={"slug", "path", *BODY_KEYS}, exclude_defaults=True
        )
        meta = {"name": self.name, **{k: v for k, v in meta.items() if k != "name"}}
        return join_front_matter(meta, compose_body(self.goal, self.approach, self.instructions))


BODY_KEYS = ("goal", "approach", "instructions")
AGENT_META_KEYS = set(AgentDef.model_fields) - {"slug", "path", *BODY_KEYS}
_SECTION_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
_NOTES = "## Notes"


def split_body(body: str) -> tuple[str, str, str]:
    """Split an agent's body into (goal, approach, the rest) by its ``## Goal`` / ``## Approach`` sections."""
    heads = list(_SECTION_RE.finditer(body))
    goal = approach = ""
    rest: list[str] = [body[: heads[0].start()] if heads else body]
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        name = m.group(1).strip().lower()
        content = body[m.end() : end].strip()
        if name == "goal" and not goal:
            goal = content
        elif name == "approach" and not approach:
            approach = content
        elif name == "notes" and len(rest) == 1 and not rest[0].strip():
            rest.append(content)
        else:
            rest.append(body[m.start() : end])
    return goal, approach, "\n".join(r.strip("\n") for r in rest if r.strip()).strip()


def compose_body(goal: str, approach: str, rest: str) -> str:
    parts = []
    if goal.strip():
        parts.append(f"## Goal\n\n{goal.strip()}")
    if approach.strip():
        parts.append(f"## Approach\n\n{approach.strip()}")
    rest = rest.strip()
    if rest:
        # text after the sections needs its own heading, or it would be read as part of the approach
        needs_head = bool(parts) and not rest.startswith("## ")
        parts.append(f"{_NOTES}\n\n{rest}" if needs_head else rest)
    return "\n\n".join(parts)


def parse_agent(path: str, text: str) -> AgentDef:
    meta, body = split_front_matter(text)
    if "name" not in meta:
        meta["name"] = title_of(path, body)
    clash = set(meta) & set(BODY_KEYS)
    if clash:
        raise DefinitionError(f"{sorted(clash)} belong in the body as `## Goal` / `## Approach` sections")
    goal, approach, rest = split_body(body)
    try:
        return AgentDef.model_validate(
            {
                **meta,
                "slug": slug_of(path),
                "path": path,
                "goal": goal,
                "approach": approach,
                "instructions": rest,
            }
        )
    except ValidationError as e:
        raise DefinitionError(_fmt(e)) from e


def agent_sections_changed(before: AgentDef, after: AgentDef) -> set[str]:
    """Which parts of an agent file differ: ``goal``, ``approach`` and/or ``other``."""
    changed = set()
    if before.goal.strip() != after.goal.strip():
        changed.add("goal")
    if before.approach.strip() != after.approach.strip():
        changed.add("approach")
    rest_b = before.model_dump(exclude={"goal", "approach"})
    rest_a = after.model_dump(exclude={"goal", "approach"})
    if rest_b != rest_a:
        changed.add("other")
    return changed


# --------------------------------------------------------------------------- rules


class RuleDef(_Strict):
    path: str = ""
    title: str = ""
    applies_to: list[str] | Literal["all"] = "all"
    expires: date | None = None
    body: str = ""

    def active(self, agent: str, today: date) -> bool:
        if self.expires is not None and self.expires < today:
            return False
        return self.applies_to == "all" or agent in self.applies_to


def parse_rule(path: str, text: str) -> RuleDef:
    meta, body = split_front_matter(text)
    if not body.strip():
        raise DefinitionError("A rule needs a body: the rule itself, in plain language.")
    try:
        return RuleDef.model_validate(
            {**meta, "path": path, "title": title_of(path, body), "body": body.strip()}
        )
    except ValidationError as e:
        raise DefinitionError(_fmt(e)) from e


# --------------------------------------------------------------------------- dashboards & queries


class VariableSpec(_Strict):
    name: str
    label: str = ""
    query: QuerySpec | None = None
    values: list[Any] | None = None
    value_field: str | None = None
    text_field: str | None = None
    default: Any = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", v):
            raise ValueError("variable names are lowercase identifiers, e.g. `customer`")
        return v

    @model_validator(mode="after")
    def _source(self) -> Self:
        if self.query is None and self.values is None:
            raise ValueError("a variable needs `query` or `values`")
        return self


class DashboardDef(_Strict):
    slug: str = ""
    path: str = ""
    title: str
    description: str = ""
    variables: list[VariableSpec] = Field(default_factory=list)
    panels: list[PanelSpec] = Field(default_factory=list)


class SavedQueryDef(_Strict):
    slug: str = ""
    path: str = ""
    title: str
    description: str = ""
    params: list[str] = Field(default_factory=list)
    query: QuerySpec


def _load_yaml(text: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise DefinitionError(f"Invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise DefinitionError("The file must contain a YAML mapping")
    return data


def parse_dashboard(path: str, text: str) -> DashboardDef:
    data = _load_yaml(text)
    try:
        return DashboardDef.model_validate({**data, "slug": slug_of(path), "path": path})
    except ValidationError as e:
        raise DefinitionError(_fmt(e)) from e


def parse_query(path: str, text: str) -> SavedQueryDef:
    data = _load_yaml(text)
    try:
        return SavedQueryDef.model_validate({**data, "slug": slug_of(path), "path": path})
    except ValidationError as e:
        raise DefinitionError(_fmt(e)) from e


# --------------------------------------------------------------------------- evals


class Expectation(_Strict):
    """Exactly one check. Deterministic where possible, ``judge`` for everything else."""

    finding: str | None = None
    """A finding whose key, title or entity contains this text must be reported."""
    no_finding: str | None = None
    mentions: str | None = None
    """The output (document + findings) must mention this text (case-insensitive)."""
    not_mentions: str | None = None
    max_tool_calls: int | None = None
    judge: str | None = None
    """A statement about the output that an LLM judge grades as true or false."""

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if sum(v is not None for v in self.model_dump().values()) != 1:
            raise ValueError("each expectation has exactly one check, e.g. `- finding: copperleaf`")
        return self

    def describe(self) -> str:
        k, v = next((k, v) for k, v in self.model_dump().items() if v is not None)
        return f"{k.replace('_', ' ')}: {v}"


class EvalCaseDef(_Strict):
    path: str = ""
    agent: str = ""
    title: str
    description: str = ""
    input: str = ""
    snapshot: int | None = None
    """Recorded source data to replay (id); ``None`` runs against the live sources."""
    expect: list[Expectation] = Field(default_factory=list, min_length=1)


def parse_eval(path: str, text: str) -> EvalCaseDef:
    data = _load_yaml(text)
    parts = path.split("/")
    agent = parts[1] if len(parts) >= 3 else ""
    if not agent:
        raise DefinitionError("Eval cases live in evals/<agent-slug>/<case>.yaml")
    try:
        return EvalCaseDef.model_validate({**data, "path": path, "agent": agent})
    except ValidationError as e:
        raise DefinitionError(_fmt(e)) from e


def eval_case_to_file(case: EvalCaseDef) -> str:
    data = case.model_dump(mode="json", exclude={"path", "agent"}, exclude_defaults=True)
    data["expect"] = [e.model_dump(exclude_none=True) for e in case.expect]
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


# --------------------------------------------------------------------------- validation


def validate_file(path: str, text: str) -> None:
    """Raise :class:`DefinitionError` with a readable message if ``text`` is not a valid ``path``."""
    kind = kind_of(path)
    if kind in ("dashboard", "query", "eval") and not path.endswith((".yaml", ".yml")):
        raise DefinitionError(f"{kind} files are YAML (.yaml)")
    if kind in ("fact", "playbook", "rule", "agent") and not path.endswith(".md"):
        raise DefinitionError(f"{kind} files are markdown (.md)")
    if kind == "agent":
        parse_agent(path, text)
    elif kind == "rule":
        parse_rule(path, text)
    elif kind == "dashboard":
        parse_dashboard(path, text)
    elif kind == "query":
        parse_query(path, text)
    elif kind == "eval":
        parse_eval(path, text)
    else:
        split_front_matter(text)


def _fmt(e: ValidationError) -> str:
    msgs = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err["loc"])
        msgs.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return "; ".join(msgs)
