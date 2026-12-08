"""Agent construction: tools, instructions and model resolution, shared by runs and chats."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models import Model

from ..config import DEMO_MODEL
from ..connectors.registry import ConnectorSet
from ..domain import LearningProposal
from ..knowledge.wiki import Wiki
from ..models import Flow, Project
from .codemode import CodeSandbox, code_mode_api_doc
from .trace import Recorder, preview

Mode = Literal["check", "training", "chat"]


@dataclass
class AgentDeps:
    project: Project
    wiki: Wiki
    connectors: ConnectorSet
    recorder: Recorder
    sandbox: CodeSandbox | None
    session_factory: Any
    """Callable returning a context-managed SQLAlchemy session (``Database.session``)."""
    source: str = "run"
    source_ref: str | None = None
    proposals: list[int] = field(default_factory=list)


# --------------------------------------------------------------------------- tools


async def run_code(ctx: RunContext[AgentDeps], code: str) -> str:
    """Run a Python snippet in a sandbox where every data source is an importable module.

    Use this to fetch from several sources at once and aggregate before looking at results:
    ``import asyncio, crm, warehouse`` then ``await asyncio.gather(...)``. All source functions
    are async and take keyword arguments only. The value of the last expression is returned,
    and ``print`` output is captured. Variables persist between calls. Return compact,
    aggregated data (not raw dumps) to keep the context small.
    """
    if ctx.deps.sandbox is None:
        raise ModelRetry("Code mode is disabled for this flow; use call_tool instead.")
    return await ctx.deps.sandbox.run(code)


async def call_tool(
    ctx: RunContext[AgentDeps], source: str, tool: str, args: dict[str, Any] | None = None
) -> str:
    """Call a single tool of a data source directly, e.g. source='crm', tool='list_accounts'."""
    with ctx.deps.recorder.timed("tool", f"{source}.{tool}", args=args or {}) as res:
        try:
            result = await ctx.deps.connectors.call(source, tool, args or {})
        except Exception as e:
            res["_failed"] = True
            res["error"] = str(e)
            raise ModelRetry(str(e)) from e
        res["result_preview"] = preview(result, 400)
    return preview(result, 20_000)


async def wiki_search(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search the project knowledge base. Returns matching pages with a snippet."""
    with ctx.deps.recorder.timed("wiki", f"Search knowledge base: {query}"):
        hits = ctx.deps.wiki.search(query)
    if not hits:
        return "No matching pages."
    return "\n".join(f"- {h.path} ({h.title}): …{h.snippet}…" for h in hits)


async def wiki_read(ctx: RunContext[AgentDeps], page: str) -> str:
    """Read a page of the project knowledge base, e.g. 'customers/copperleaf.md'."""
    with ctx.deps.recorder.timed("wiki", f"Read {page}"):
        content = ctx.deps.wiki.read(page)
    return content if content is not None else f"Page {page!r} does not exist."


async def remember(ctx: RunContext[AgentDeps], page: str, title: str, content: str, reason: str) -> str:
    """Propose an addition to the knowledge base (reviewed by a human before it is applied).

    Use it when the user teaches you something durable: a customer context, a known issue,
    a threshold, what is expected / not actionable, who owns what. ``content`` is a short,
    self-contained markdown note that is appended to ``page``.
    """
    learning = LearningProposal(page=page, title=title, content=content, reason=reason)
    with ctx.deps.session_factory() as s:
        project = s.merge(ctx.deps.project, load=True)
        wiki = Wiki(ctx.deps.wiki.dir.parent, project)
        proposal = wiki.propose(s, learning, source=ctx.deps.source, source_ref=ctx.deps.source_ref)
        ctx.deps.proposals.append(proposal.id)
        status = proposal.status
    ctx.deps.recorder.note(f"Proposed knowledge update to {page}", content=content, reason=reason)
    if status == "accepted":
        return f"Saved to {page}."
    return f"Proposed an update to {page}; it will be applied once a human approves it."


# --------------------------------------------------------------------------- instructions

_ROLE = {
    "check": (
        "You are an autonomous analyst running a recurring check for a product team. You look "
        "across several systems, correlate signals, and surface what is unusual or actionable — "
        "the way an experienced engineer, CSM or PM would when going through their dashboards. "
        "Plain threshold alerts already exist; your value is in combining sources, explaining "
        "*why* something matters, and staying quiet about noise."
    ),
    "training": (
        "You are onboarding onto a new recurring check. Explore the data sources systematically, "
        "learn what 'normal' looks like (baselines, typical ranges, seasonality, entity profiles), "
        "and write it down as knowledge-base notes so future checks can tell normal from odd. "
        "Do not report issues; produce durable, factual knowledge."
    ),
    "chat": (
        "You are the analyst behind a briefing, answering follow-up questions (drill-down). "
        "Investigate with the tools when needed, cite numbers and sources, and be concise. When "
        "the user corrects you or shares context worth keeping, call `remember` to propose it for "
        "the knowledge base."
    ),
}

_REPORT_STYLE = """\
## How to write the report
- Audience: a busy reader with two minutes. Lead with the conclusion. No filler.
- `headline`: one sentence with the most important takeaway (or that all is well).
- `insights`: only things that are actionable or genuinely noteworthy, most severe first. Each
  needs concrete evidence with numbers and the source, a recommended action, and an honest
  confidence. Prefer one insight that combines signals across sources over several fragments.
- Reuse the `key` of a previous insight when it is the same underlying issue, so it is tracked
  as ongoing rather than new.
- `blocks`: pick 1-4 supporting views that help understand *this* situation (e.g. a time series
  of the metric that moved, a table of affected entities, an entity health grid, KPI tiles).
  Keep series short (<= 30 points). Do not include views that show nothing interesting.
- `all_clear`: short phrases of what you checked and found fine.
- `learnings`: durable facts that future runs should know (baselines, entity context, data
  quirks). Not one-off observations. Each is reviewed by a human before it is saved.
"""


def build_instructions(
    mode: Mode,
    *,
    project: Project,
    flow: Flow | None,
    wiki: Wiki,
    connectors: ConnectorSet,
    code_mode: bool,
    today: date,
    context: str = "",
    guidance: str = "",
) -> str:
    parts = [_ROLE[mode], f"Today is {today.isoformat()} ({today.strftime('%A')})."]
    parts.append(f"## Project: {project.name}\n{project.description}".strip())
    if flow is not None:
        flow_txt = f"## Flow: {flow.name}\n{flow.description}\n\n{flow.instructions}".strip()
        if flow.audience:
            flow_txt += f"\n\nAudience of the report: {flow.audience}"
        parts.append(flow_txt)
    if guidance:
        parts.append(f"## Extra guidance for this run\n{guidance}")

    src = ["## Data sources"]
    for name, oc in sorted(connectors.connectors.items()):
        src.append(f"- `{name}`: {oc.connector.description} ({len(oc.tools)} tools)")
    for name, err in connectors.errors.items():
        src.append(f"- `{name}`: UNAVAILABLE ({err}). Mention this as a data gap if it matters.")
    if not connectors.connectors and not connectors.errors:
        src.append("(no data sources configured)")
    parts.append("\n".join(src))

    if code_mode and connectors.connectors:
        parts.append(
            "## Code mode\nPrefer `run_code` for anything that needs more than one call: fetch "
            "in parallel with `asyncio.gather`, aggregate in code and return a compact result. "
            "Available modules and functions:\n```python\n" + code_mode_api_doc(connectors) + "\n```"
        )
    else:
        catalogue = []
        for name, oc in sorted(connectors.connectors.items()):
            for t in oc.tools:
                catalogue.append(
                    f"- {name}.{t.name}: {t.description} params={json.dumps(t.parameters.get('properties', {}))}"
                )
        if catalogue:
            parts.append("## Tools (use `call_tool`)\n" + "\n".join(catalogue))

    parts.append("## Knowledge base (shared by all flows of this project)\n" + wiki.render_for_prompt())
    if context:
        parts.append(context)
    if mode == "check":
        parts.append(_REPORT_STYLE)
    return "\n\n".join(parts)


# --------------------------------------------------------------------------- factory


def resolve_model(model: str, mode: Mode) -> Model | str:
    if model == DEMO_MODEL:
        from ..demo.model import demo_model

        return demo_model(mode)
    return model


def build_agent[OutputT](
    model: str, mode: Mode, output_type: type[OutputT], *, code_mode: bool
) -> Agent[AgentDeps, OutputT]:
    tools: list[Any] = [call_tool, wiki_search, wiki_read]
    if code_mode:
        tools.insert(0, run_code)
    if mode == "chat":
        tools.append(remember)
    return Agent(
        resolve_model(model, mode),
        deps_type=AgentDeps,
        output_type=output_type,
        tools=tools,
        retries=3,
    )
