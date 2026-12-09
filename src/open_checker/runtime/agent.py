"""Agent construction: tools, instructions and output, all driven by the agent's definition file.

Code describes *capabilities* (which tools exist, the output format, how proposals work).
Everything about *behavior* (role, priorities, tone, what matters) comes from workspace files:
the agent's instructions, its skills (playbooks), binding rules and facts.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

import yaml
from pydantic_ai import Agent, DeferredToolRequests, ModelRetry, RunContext
from pydantic_ai.exceptions import ApprovalRequired as PauseForApproval
from pydantic_ai.models import Model
from sqlalchemy import select

from ..config import DEMO_MODEL
from ..connectors.registry import ApprovalRequired, ConnectorSet
from ..domain import PanelProblem, extract_panels, missing_required, output_model
from ..frames import summarize
from ..knowledge.defs import AgentDef, DefinitionError, OutputSpec, PanelSpec, QuerySpec
from ..knowledge.store import InvalidPath, Store
from ..llm import ModelRegistry
from ..models import Comment, EvalRun, Finding, Project, Run
from .codemode import CodeSandbox, code_mode_api_doc
from .queries import QueryContext, QueryError, py_literal
from .trace import Recorder, preview


class RuntimeHooks(Protocol):
    def on_proposal(self, proposal_id: int) -> str: ...

    def request_approval(self, deps: AgentDeps, req: ApprovalRequired, reason: str) -> str: ...

    async def run_child(self, deps: AgentDeps, slug: str, input: str) -> str: ...

    def action_done(self, deps: AgentDeps, tool_call_id: str, result: dict[str, Any]) -> None: ...


@dataclass
class AgentDeps:
    project: Project
    agent: AgentDef
    store: Store
    connectors: ConnectorSet
    queries: QueryContext
    recorder: Recorder
    session_factory: Any
    """Callable returning a context-managed SQLAlchemy session (``Database.session``)."""
    hooks: RuntimeHooks
    today: date
    sandbox: CodeSandbox | None = None
    run_id: int | None = None
    source: str = "run"
    source_ref: str | None = None
    dry_run: bool = False
    """Eval runs: proposals, approvals and child agents are simulated, nothing is written."""
    depth: int = 0
    reflect: bool = False
    """A reflection run: the agent reviews its own recent work instead of doing its task."""
    proposals: list[int] = field(default_factory=list)

    @property
    def can_pause(self) -> bool:
        """Runs (not conversations or evals) pause for approval and resume once a human decides."""
        return self.source == "run" and not self.dry_run and self.run_id is not None


# =========================================================================== tools: sources


async def call_tool(
    ctx: RunContext[AgentDeps], source: str, tool: str, args: dict[str, Any] | None = None, reason: str = ""
) -> str:
    """Call one tool of a data source, e.g. source='crm', tool='list_accounts'.

    Some tools need human approval (their policy is 'ask'): the run then pauses until a human
    approves or rejects the call, shown with your ``reason``, and you get the result (or their
    answer) back. Say why you want to make the call.
    """
    deps, approved = ctx.deps, ctx.tool_call_approved
    pause, result = False, None
    with deps.recorder.timed("tool", f"{source}.{tool}", args=args or {}) as res:
        if approved:
            res["approval"] = "approved by a human"
        try:
            result = await deps.connectors.call(source, tool, args or {}, approved=approved)
        except ApprovalRequired as req:
            if deps.can_pause:
                res["approval"] = "waiting for a human to approve"
                pause = True
            else:
                msg = deps.hooks.request_approval(deps, req, reason)
                res["approval"] = msg
                return msg
        except Exception as e:
            res["_failed"] = True
            res["error"] = str(e)
            if approved and ctx.tool_call_id:
                deps.hooks.action_done(deps, ctx.tool_call_id, {"error": str(e)})
            raise ModelRetry(str(e)) from e
        else:
            res["result_preview"] = preview(result, 400)
    if pause:
        raise PauseForApproval(metadata={"reason": reason, "source": source, "tool": tool})
    if approved and ctx.tool_call_id:
        deps.hooks.action_done(deps, ctx.tool_call_id, {"value": result})
    return preview(result, 20_000)


async def run_code(ctx: RunContext[AgentDeps], code: str) -> str:
    """Run a Python snippet in a sandbox where every data source is an importable module.

    Use it to fetch from several sources at once and aggregate before looking at results:
    ``import asyncio, crm, warehouse`` then ``await asyncio.gather(...)``. All functions are async
    and take keyword arguments only. The value of the last expression is returned and ``print``
    output is captured. Variables persist between calls. Return compact, aggregated data.
    """
    if ctx.deps.sandbox is None:
        raise ModelRetry("Code mode is not enabled for this agent; use call_tool instead.")
    return await ctx.deps.sandbox.run(code)


async def save_snippet(
    ctx: RunContext[AgentDeps], name: str, code: str, description: str, params: list[str] | None = None
) -> str:
    """Save a code snippet that worked, so later runs reuse it instead of rewriting it.

    ``code`` is what you ran with `run_code` (sources are importable modules; the value of the last
    expression is the result). ``params`` are variable names the code uses without defining them;
    they are set before it runs, e.g. params=['days'] and code using ``days``. ``description`` says
    what it returns. Saving under an existing name replaces that snippet (e.g. to fix it).
    """
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug or not code.strip():
        raise ModelRetry("A snippet needs a name and code.")
    doc = {
        "title": name,
        "description": description,
        "params": params or [],
        "query": {"code": code.strip() + "\n"},
    }
    content = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100)
    reason = f"Reusable snippet: {description}"
    return await _propose(ctx.deps, f"queries/{slug}.yaml", content, reason, "replace")


async def run_snippet(ctx: RunContext[AgentDeps], name: str, params: dict[str, Any] | None = None) -> str:
    """Run a saved snippet (see "Saved snippets" in your instructions) with values for its params."""
    deps = ctx.deps
    if deps.sandbox is None:
        raise ModelRetry("Code mode is not enabled for this agent.")
    try:
        q = deps.store.saved_query(name)
    except (KeyError, ValueError, InvalidPath, DefinitionError) as e:
        raise ModelRetry(str(e)) from e
    if not q.query.code:
        raise ModelRetry(f"{name} is not a code snippet; use it in a dashboard or panel instead.")
    values = params or {}
    missing = [p for p in q.params if p not in values]
    if missing:
        raise ModelRetry(f"Missing params: {missing}")
    prelude = "".join(f"{k} = {py_literal(v)}\n" for k, v in values.items())
    return await deps.sandbox.run(prelude + q.query.code, label=f"snippet {q.slug}")


# =========================================================================== tools: knowledge


async def search_knowledge(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search all workspace files (facts, playbooks, rules, dashboards, ...). Returns paths and snippets."""
    with ctx.deps.recorder.timed("knowledge", f"Search: {query}"):
        hits = ctx.deps.store.search(query)
    if not hits:
        return "No matching files."
    return "\n".join(f"- {h.path} ({h.title}): …{h.snippet}…" for h in hits)


async def read_page(ctx: RunContext[AgentDeps], path: str) -> str:
    """Read a workspace file, e.g. 'customers/copperleaf.md' or 'playbooks/investigating.md'."""
    with ctx.deps.recorder.timed("knowledge", f"Read {path}"):
        try:
            content = ctx.deps.store.read(path)
        except InvalidPath as e:
            raise ModelRetry(str(e)) from e
    return content if content is not None else f"{path!r} does not exist."


async def propose_change(
    ctx: RunContext[AgentDeps], path: str, content: str, reason: str, mode: str = "append"
) -> str:
    """Propose a change to a workspace file. Humans review it unless your policy allows applying it.

    - Your own approach: use `update_approach` instead.
    - Facts (``customers/x.md``, ``baselines.md``, …): durable knowledge. Use mode='append' to add a note.
    - Rules (``rules/<name>.md``): one short binding statement. Front matter may set ``applies_to`` (list of
      agent slugs) and ``expires`` (YYYY-MM-DD). Use when a human states something that must always hold.
    - Playbooks (``playbooks/x.md``) and agent instructions (``agents/<slug>.md``): how work is done. Use
      mode='replace' with the complete new content.
    - Dashboards (``dashboards/x.yaml``) and eval cases (``evals/<agent>/x.yaml``): mode='replace' with full YAML.
    - mode='delete' (content ignored) retires a file, e.g. a rule that is now part of your approach.

    ``reason`` explains why, citing what you observed or what the human said.
    """
    if mode not in ("append", "replace", "delete"):
        raise ModelRetry("mode must be 'append', 'replace' or 'delete'")
    return await _propose(ctx.deps, path, content, reason, mode)


async def update_approach(ctx: RunContext[AgentDeps], approach: str, reason: str) -> str:
    """Replace your approach (the `## Approach` section of your file) with an improved version.

    Your approach is how you go about your goal, step by step: what to check, in which order, with
    which sources, tools and dashboards, which thresholds and exceptions matter. Write the complete
    new approach as a numbered markdown list; keep the steps that work. Your goal is not yours to
    change. ``reason`` cites the evidence (feedback, corrections, results, failures).
    """
    deps = ctx.deps
    try:
        current = deps.store.agent(deps.agent.slug)
    except (KeyError, DefinitionError) as e:
        raise ModelRetry(f"Can't read your definition: {e}") from e
    if not approach.strip():
        raise ModelRetry("The approach can't be empty.")
    updated = current.model_copy(update={"approach": approach.strip()})
    return await _propose(deps, current.path, updated.to_file(), reason, "replace")


async def _propose(deps: AgentDeps, path: str, content: str, reason: str, mode: str) -> str:
    if deps.dry_run:
        deps.recorder.note(
            f"Would propose a change to {path} (eval run: not saved)", content=content, reason=reason
        )
        return "Noted (this is an evaluation run, so nothing is saved)."
    try:
        with deps.session_factory() as s:
            proposal = deps.store.propose(
                s,
                path=path,
                content=content,
                mode=mode,
                reason=reason,
                source=deps.source,
                source_ref=deps.source_ref,
                agent=deps.agent.slug,
            )
            pid, rel = proposal.id, proposal.path
    except (InvalidPath, DefinitionError) as e:
        raise ModelRetry(f"The change was not accepted: {e}") from e
    deps.proposals.append(pid)
    outcome = deps.hooks.on_proposal(pid)
    deps.recorder.note(
        f"Proposed a change to {rel}", content=content, reason=reason, mode=mode, outcome=outcome
    )
    return outcome


# =========================================================================== tools: dashboards


def _dash_summary(rendered: dict[str, Any], max_rows: int = 40) -> str:
    out = []
    for v in rendered["variables"]:
        out.append(f"variable {v['name']} = {v['value']!r}")
    for p in rendered["panels"]:
        spec = p["spec"]
        out.append(f"\n## panel: {spec.get('title') or '(untitled)'} [{spec.get('viz')}]")
        if p["error"]:
            out.append(f"error: {p['error']}")
            continue
        from ..frames import Frame

        out.append(summarize([Frame.model_validate(f) for f in p["frames"]], max_rows))
    return "\n".join(out)


async def list_dashboards(ctx: RunContext[AgentDeps]) -> str:
    """List the project's dashboards with their variables and panels."""
    dashes, errors = ctx.deps.store.dashboards()
    if not dashes:
        return "No dashboards."
    lines = []
    for d in dashes:
        vars_ = ", ".join(f"${v.name}" for v in d.variables) or "none"
        panels = "; ".join(p.title or p.viz for p in d.panels)
        lines.append(f"- {d.slug}: {d.title} (variables: {vars_}) — panels: {panels}")
    lines += [f"- {p}: INVALID ({e})" for p, e in errors.items()]
    return "\n".join(lines)


async def run_dashboard(
    ctx: RunContext[AgentDeps], slug: str, variables: dict[str, Any] | None = None
) -> str:
    """Run every panel of a dashboard for the given variable values and return the data as compact tables.

    Use it to go through a dashboard the way a person would, e.g. once per customer. Omitted
    variables take their default (the first option).
    """
    try:
        dash = ctx.deps.store.dashboard(slug)
    except (KeyError, DefinitionError) as e:
        raise ModelRetry(str(e)) from e
    with ctx.deps.recorder.timed("dashboard", f"Run dashboard {slug}", variables=variables or {}):
        rendered = await ctx.deps.queries.dashboard(dash, variables or {})
    return _dash_summary(rendered)


async def dashboard_options(ctx: RunContext[AgentDeps], slug: str, variable: str) -> str:
    """The possible values of a dashboard variable (e.g. all customers), as JSON."""
    try:
        dash = ctx.deps.store.dashboard(slug)
        var = next(v for v in dash.variables if v.name == variable)
    except (KeyError, StopIteration, DefinitionError) as e:
        raise ModelRetry(f"No variable {variable!r} on dashboard {slug!r}") from e
    try:
        return json.dumps(await ctx.deps.queries.variable_options(var, {}), default=str)
    except QueryError as e:
        raise ModelRetry(str(e)) from e


# =========================================================================== tools: workspace


async def recent_runs(ctx: RunContext[AgentDeps], agent: str | None = None, limit: int = 10) -> str:
    """Recent runs of all agents (or one), newest first, with status and finding counts."""
    with ctx.deps.session_factory() as s:
        q = select(Run).where(Run.project_id == ctx.deps.project.id, Run.trigger != "eval")
        if agent:
            q = q.where(Run.agent == agent)
        runs = s.scalars(q.order_by(Run.created_at.desc()).limit(min(limit, 50))).all()
        lines = []
        for r in runs:
            n = len(
                s.scalars(select(Finding.id).where(Finding.run_id == r.id, Finding.state != "resolved")).all()
            )
            lines.append(
                f"- run {r.id} [{r.agent}] {r.created_at:%Y-%m-%d %H:%M} {r.status} ({n} open findings)"
            )
    return "\n".join(lines) or "No runs yet."


async def read_run(ctx: RunContext[AgentDeps], run_id: int) -> str:
    """A run's document, findings with human feedback, and comments."""
    with ctx.deps.session_factory() as s:
        run = s.get(Run, run_id)
        if run is None or run.project_id != ctx.deps.project.id:
            raise ModelRetry(f"Run {run_id} not found")
        parts = [
            f"# Run {run.id} of {run.agent} ({run.created_at:%Y-%m-%d}, {run.status})",
            run.document or "",
        ]
        for f in s.scalars(select(Finding).where(Finding.run_id == run_id).order_by(Finding.position)):
            fb = (
                f" — feedback: {f.feedback}{': ' + f.feedback_note if f.feedback_note else ''}"
                if f.feedback
                else ""
            )
            parts.append(f"- finding `{f.key}` [{f.state}] {f.title} {f.labels}{fb}")
        for c in s.scalars(select(Comment).where(Comment.run_id == run_id)):
            parts.append(
                f"- comment ({c.kind}) on {c.target_type} {('“' + c.quote + '” ') if c.quote else ''}: {c.body}"
            )
    return "\n".join(parts)[:20_000]


async def recent_feedback(ctx: RunContext[AgentDeps], limit: int = 30) -> str:
    """Recent human feedback across agents: finding ratings and comments, newest first."""
    with ctx.deps.session_factory() as s:
        pid = ctx.deps.project.id
        items: list[tuple[Any, str]] = []
        for f in s.scalars(
            select(Finding).where(Finding.project_id == pid, Finding.feedback.is_not(None)).limit(limit)
        ):
            note = f": {f.feedback_note}" if f.feedback_note else ""
            items.append(
                (f.created_at, f"[{f.agent}] finding `{f.key}` {f.title!r} rated {f.feedback}{note}")
            )
        for c in s.scalars(select(Comment).where(Comment.project_id == pid).limit(limit)):
            quote = f" on “{c.quote[:120]}”" if c.quote else ""
            items.append((c.created_at, f"[{c.agent or '-'}] {c.kind} on {c.target_type}{quote}: {c.body}"))
    items.sort(key=lambda x: x[0], reverse=True)
    return "\n".join(f"- {t:%Y-%m-%d} {txt}" for t, txt in items[:limit]) or "No feedback yet."


async def eval_results(ctx: RunContext[AgentDeps], limit: int = 5) -> str:
    """Results of the most recent evaluation runs: which test cases pass and which checks fail."""
    with ctx.deps.session_factory() as s:
        evs = s.scalars(
            select(EvalRun)
            .where(EvalRun.project_id == ctx.deps.project.id)
            .order_by(EvalRun.created_at.desc())
            .limit(limit)
        ).all()
        lines = []
        for e in evs:
            lines.append(f"## eval run {e.id} ({e.created_at:%Y-%m-%d}, {e.status}) {e.summary}")
            for r in e.results:
                failed = [c["expectation"] for c in r.get("checks", []) if c.get("passed") is False]
                lines.append(
                    f"- {r['case']} [{r['variant']}]: {'pass' if r['passed'] else 'FAIL'} {failed or ''}"
                )
    return "\n".join(lines) or "No evaluations yet."


# =========================================================================== tools: agents


async def run_agent(ctx: RunContext[AgentDeps], slug: str, input: str) -> str:
    """Hand a task to another agent of this project and wait for its document."""
    if slug == ctx.deps.agent.slug:
        raise ModelRetry("An agent cannot run itself.")
    return await ctx.deps.hooks.run_child(ctx.deps, slug, input)


TOOL_GROUPS: dict[str, list[Any]] = {
    "sources": [call_tool],
    "code": [run_code, run_snippet, save_snippet],
    "knowledge": [search_knowledge, read_page, propose_change, update_approach],
    "dashboards": [list_dashboards, run_dashboard, dashboard_options],
    "workspace": [recent_runs, read_run, recent_feedback, eval_results],
    "agents": [run_agent],
}
REFLECT_TOOLS: list[Any] = [
    search_knowledge,
    read_page,
    propose_change,
    update_approach,
    recent_runs,
    read_run,
    recent_feedback,
    eval_results,
]


def tools_for(agent: AgentDef, *, reflect: bool = False) -> list[Any]:
    if reflect:
        return list(REFLECT_TOOLS)
    tools: list[Any] = []
    for group in agent.tools:
        if group == "setup":
            from .setup import SETUP_TOOLS

            tools.extend(SETUP_TOOLS)
            continue
        tools.extend(t for t in TOOL_GROUPS.get(group, []) if t not in tools)
    if "code" in agent.tools and call_tool not in tools:
        tools.append(call_tool)  # tools that need approval can't be called from code
    return tools


# =========================================================================== instructions

MECHANICS = """\
## How this workspace works (capabilities, not opinions)
- You are an agent in a workspace shared by a team and other agents. Everything that shapes your
  behavior is in files the team can edit: your instructions, playbooks (skills), binding rules and
  facts. Follow them; when they conflict, rules win, then your instructions, then playbooks.
- Your output is a markdown **document**. You can embed panels — live visualizations of data — as
  fenced ```panel blocks containing YAML, for example:
  ```panel
  title: Daily active users, Copperleaf
  viz: timeseries          # timeseries | bar | stat | table | status | text
  query: {source: warehouse, tool: daily_usage, args: {account_id: copperleaf, days: 21}}
  options: {unit: users, highlight_from: "2026-12-05"}
  ```
  Instead of `query`, use `data:` with inline rows (a list of objects) for numbers you computed.
  The first time-like column is the x axis; numeric columns are series. `status` panels show one tile
  per row, coloured by a `status` column (good | watch | critical | unknown). Only add panels that
  help the reader; never more than the situation needs.
- When the team teaches you something, or you learn something durable, use `propose_change`. Proposals
  are reviewed by a human unless your policy allows applying them; say why in `reason`.
"""


def _snippet_section(store: Store) -> str:
    snippets = [q for q in store.saved_queries() if q.query.code]
    if not snippets:
        return ""
    lines = [
        f"- {q.slug}({', '.join(q.params)}): {q.description or q.title}"
        for q in sorted(snippets, key=lambda q: q.slug)
    ]
    return (
        "## Saved snippets (working code from earlier runs: `run_snippet` them before writing new code; "
        "fix one by saving it again under the same name)\n" + "\n".join(lines)
    )


def _source_section(cs: ConnectorSet, code_mode: bool) -> str:
    src = ["## Data sources"]
    for name, oc in sorted(cs.connectors.items()):
        asks = [t for t, p in oc.policy.items() if p == "ask"]
        extra = f" — needs approval for: {', '.join(asks)}" if asks else ""
        src.append(f"- `{name}`: {oc.connector.description} ({len(cs.visible_tools(name))} tools){extra}")
    for name, err in cs.errors.items():
        src.append(f"- `{name}`: UNAVAILABLE ({err}). Mention it as a data gap if it matters.")
    if not cs.connectors and not cs.errors:
        src.append("(no data sources)")
    out = ["\n".join(src)]
    if not cs.connectors:
        return out[0]
    if code_mode:
        extra = {
            "dashboards": [
                "run(slug: str, variables: dict = {})  # -> [{title, viz, rows}] per panel",
                "options(slug: str, variable: str)  # -> [{value, text}]",
            ]
        }
        out.append(
            "## Code mode\nPrefer `run_code` for anything that needs more than one call: fetch in parallel "
            "with `asyncio.gather`, aggregate in code and return a compact result. When a snippet works and "
            "you'll need it again, save it with `save_snippet`; next time, run it with `run_snippet` instead "
            "of exploring again. Modules:\n```python\n" + code_mode_api_doc(cs, extra) + "\n```"
        )
    else:
        cat = []
        for name in sorted(cs.connectors):
            for t in cs.visible_tools(name):
                cat.append(
                    f"- {name}.{t.name}: {t.description} params={json.dumps(t.parameters.get('properties', {}))}"
                )
        out.append("## Tools (use `call_tool`)\n" + "\n".join(cat))
    return "\n\n".join(out)


REFLECT = """\
## Reflection (this run)
You are not doing your task now: you are reflecting on how your recent work served your goal, so
that your next runs are better. Below is what happened since your last reflection: your runs,
the team's feedback and corrections, approvals, changes they accepted or rejected, and test results.

1. Look for patterns, not single events: the same correction twice, findings repeatedly rated not
   useful (or useful), steps that failed or never yielded anything, questions the team keeps asking,
   tests that fail.
2. Improve your approach with `update_approach`: keep what works, add or sharpen steps the evidence
   asks for (which sources, thresholds, exceptions, order), remove what doesn't help. One coherent
   numbered list, not an appended log.
3. Consolidate memory: fold rules that only apply to you into your approach and retire them
   (`propose_change` mode='delete'), merge duplicate notes, and propose durable facts you learned.
4. Never re-propose a change the team rejected unless there is new evidence, and never touch your goal:
   if the goal itself seems wrong, say so in your document.
5. If nothing needs to change, change nothing.

Your document: what you reviewed (with run ids), what you changed or proposed and why, what you
deliberately left alone, and questions for the team."""


def build_instructions(deps: AgentDeps, *, context: str = "") -> str:
    a, store = deps.agent, deps.store
    parts = [MECHANICS, f"Today is {deps.today.isoformat()} ({deps.today.strftime('%A')})."]
    parts.append(f"## Project: {deps.project.name}\n{deps.project.description}".strip())

    rules = store.active_rules(a.slug, deps.today)
    if rules:
        lines = [
            f"- {r.body.strip()}" + (f" (until {r.expires})" if r.expires else "") + f" [{r.path}]"
            for r in rules
        ]
        parts.append("## Rules (binding, set by the team)\n" + "\n".join(lines))

    parts.append(f"## You are: {a.name}\n{a.description}".strip())
    if a.goal:
        parts.append(
            "## Your goal (set by the team; everything you do serves it, and you never change it)\n" + a.goal
        )
    if a.approach:
        parts.append(
            "## Your approach (learned: follow it step by step; when feedback or results show a better way, "
            "improve it with `update_approach`)\n" + a.approach
        )
    if a.instructions:
        parts.append(("## Notes\n" if a.goal or a.approach else "") + a.instructions)
    if deps.reflect:
        parts.append(REFLECT)
        parts.append("## Facts (the team's shared knowledge)\n" + store.render_facts())
        if context:
            parts.append(context)
        return "\n\n".join(parts)
    if a.output.findings:
        parts.append(
            "Report things that need attention as `findings` as well as in the document. Reuse the key of a "
            "previously reported finding for the same underlying issue."
        )

    for path in a.skills:
        content = store.read(path)
        if content is not None:
            parts.append(f"<skill path={path!r}>\n{content.strip()}\n</skill>")
    others = [i for i in store.list_files("playbook") if i.path not in a.skills]
    if others and "knowledge" in a.tools:
        parts.append(
            "## Other playbooks (read with `read_page` when relevant)\n"
            + "\n".join(f"- {i.path}: {i.title} — {i.summary}" for i in others)
        )

    if "sources" in a.tools or "code" in a.tools:
        parts.append(_source_section(deps.connectors, deps.sandbox is not None))
        if deps.sandbox is not None and (snips := _snippet_section(store)):
            parts.append(snips)
    if "dashboards" in a.tools:
        dashes, _ = store.dashboards()
        if dashes:
            parts.append(
                "## Dashboards (run with `run_dashboard`)\n"
                + "\n".join(
                    f"- {d.slug}: {d.title} — variables: {', '.join('$' + v.name for v in d.variables) or 'none'}; "
                    f"{len(d.panels)} panels"
                    for d in dashes
                )
            )
    if "knowledge" in a.tools:
        parts.append("## Facts (the team's shared knowledge)\n" + store.render_facts())
    if context:
        parts.append(context)
    return "\n\n".join(parts)


# =========================================================================== factory


def resolve_model(
    model: str, agent: AgentDef, *, reflect: bool = False, models: ModelRegistry | None = None
) -> Model | str:
    if model == DEMO_MODEL:
        from ..demo.model import demo_model

        return demo_model("reflect" if reflect else agent.preset or "analyst")
    return models.build(model) if models is not None else model


def build_agent(
    model: str,
    agent: AgentDef,
    *,
    chat: bool = False,
    reflect: bool = False,
    models: ModelRegistry | None = None,
) -> Agent[AgentDeps, Any]:
    tools = tools_for(agent, reflect=reflect)
    if chat:
        output: Any = str
    else:
        # a run can end early, paused on tool calls that need a human's approval
        output = [output_model(OutputSpec() if reflect else agent.output), DeferredToolRequests]
    pa: Agent[AgentDeps, Any] = Agent(
        resolve_model(model, agent, reflect=reflect, models=models),
        deps_type=AgentDeps,
        output_type=output,
        tools=tools,
        retries=3,
    )

    if not chat:

        @pa.output_validator
        def _validate(ctx: RunContext[AgentDeps], out: Any) -> Any:
            if isinstance(out, DeferredToolRequests):
                return out
            try:
                extract_panels(out.document)
            except PanelProblem as e:
                raise ModelRetry(str(e)) from e
            schema = None if reflect else agent.output.schema_
            if schema is not None and (missing := missing_required(schema, out.data)):
                raise ModelRetry(f"`data` is missing required keys: {missing}")
            return out

    return pa


async def resolve_panels(queries: QueryContext, document: str) -> list[dict[str, Any]]:
    """Run the panels a document embeds, so the run keeps the data the reader saw."""
    try:
        specs = extract_panels(document)
    except PanelProblem:
        return []
    return [await queries.panel(spec, {}) for spec in specs]


def panel_from_query(query: QuerySpec, title: str = "", viz: str = "table") -> PanelSpec:
    return PanelSpec.model_validate(
        {"title": title, "viz": viz, "query": query.model_dump(exclude_none=True)}
    )
