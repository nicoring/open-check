"""The setup assistant: build sources and agents by describing them in a conversation.

A built-in agent (``builder``) that is not a workspace file. It can read API docs and sample
responses on the web, save HTTP / MCP sources (and try their tools), and draft agents with a
goal and an approach. Agent drafts are proposals: they appear in the conversation and a human
accepts them; sources are saved directly (they are local configuration, not shared knowledge).
"""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic_ai import ModelRetry, RunContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..connectors.registry import ConnectorSet, build_connector
from ..knowledge.defs import AgentDef, DefinitionError, Learning, OutputSpec, Policy, ToolGroup, Trigger
from ..knowledge.store import Store
from ..models import Connector
from .agent import AgentDeps, _propose
from .trace import preview

BUILDER = "builder"
_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")


def builder_agent() -> AgentDef:
    return AgentDef(
        slug=BUILDER,
        path="",
        name="Setup assistant",
        description="Sets up data sources and agents from a description.",
        preset=BUILDER,
        tools=["setup", "knowledge"],
        goal=GOAL,
    )


GOAL = """\
Whoever you talk to ends up with working agents for what they care about, without clicking
through forms: sources that really return data, and agents whose goal says what the person cares
about and whose approach says how to get there."""

INSTRUCTIONS = """\
## How you work
1. Understand what they want: who the agent works for, what they care about (that becomes the
   **goal**) and how they would go about it (the **approach**: numbered, concrete steps). Ask at most
   one or two short questions, only when the answer changes what you build; otherwise pick sensible
   defaults and say which.
2. Data first. Reuse an existing source when it fits. For a new REST API, find out its endpoints
   (your knowledge, or `fetch_url` on its docs or a sample request), then `save_source` with one
   endpoint per useful call, and **always** `try_source` before relying on it. Fix and retry when it
   fails. Never invent credentials: when an API needs a key, put `${ENV_NAME}` in the header and tell
   them which environment variable to set.
3. Then `save_agent`: the goal in the person's words (what matters, in order, and what good looks
   like), an approach of 3–8 steps that name the source tools to use, a schedule if it should run on
   its own, and `findings: true` only when it watches for things that need attention. The draft
   appears in this conversation for them to accept.
4. Finish with what you set up, what they need to do (accept the draft, set a key), and how to run it.

Keep replies short. Sources are project-wide and saved immediately; agent drafts wait for review.
For anything you can't do (MCP servers that need a local install, OAuth), explain the manual step."""


def describe_setup(s: Session, project_id: int, store: Store) -> str:
    lines = ["## What this project has now", "Sources:"]
    rows = s.scalars(select(Connector).where(Connector.project_id == project_id)).all()
    for r in rows:
        eps = [e.get("name") for e in (r.config or {}).get("endpoints", [])] if r.kind == "http" else []
        state = "" if r.enabled else " (disabled)"
        lines.append(
            f"- `{r.name}` ({r.kind}{state}): {r.description}"
            + (f" — endpoints: {', '.join(eps)}" if eps else "")
        )
    if not rows:
        lines.append("- (none)")
    lines.append("Agents:")
    agents, _ = store.agents()
    for a in agents:
        goal = (a.goal or a.description).strip().splitlines()
        lines.append(
            f"- `{a.slug}`: {a.name} — sources: {', '.join(a.sources) or 'all'}; "
            f"schedule: {a.schedule or 'manual'}; goal: {goal[0] if goal else '—'}"
        )
    if not agents:
        lines.append("- (none)")
    return "\n".join(lines)


# --------------------------------------------------------------------------- tools


def _public_url(url: str) -> str:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ModelRetry("Only http(s) URLs.")
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except OSError as e:
        raise ModelRetry(f"Can't resolve {u.hostname}: {e}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ModelRetry("Only public addresses can be fetched.")
    return url


async def fetch_url(ctx: RunContext[AgentDeps], url: str, max_chars: int = 6000) -> str:
    """GET a public URL (API docs, or a sample API request) and return the start of the response."""
    with ctx.deps.recorder.timed("tool", f"GET {url}") as res:
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                resp = await client.get(_public_url(url))
        except httpx.HTTPError as e:
            res["_failed"] = True
            raise ModelRetry(f"Request failed: {e}") from e
        text = resp.text
        res["result_preview"] = f"{resp.status_code}, {len(text)} chars"
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S | re.I)
    if "html" in resp.headers.get("content-type", ""):
        body = re.sub(r"<[^>]+>", " ", body)
        body = re.sub(r"\s+", " ", body)
    return (
        f"HTTP {resp.status_code} ({resp.headers.get('content-type', '')})\n"
        + body[: max(500, min(max_chars, 20_000))]
    )


async def save_source(
    ctx: RunContext[AgentDeps],
    name: str,
    description: str,
    kind: str = "http",
    base_url: str | None = None,
    endpoints: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
    mcp: dict[str, Any] | None = None,
) -> str:
    """Create or update a data source of this project.

    kind='http' (REST/JSON APIs): ``base_url`` plus ``endpoints``, each
    ``{"name": "top_stories", "method": "GET", "path": "/topstories.json", "description": "...",
    "params": {"id": {"type": "integer", "description": "...", "required": true}}}``. Params named in
    ``{...}`` in the path go into the path, the rest into the query string (GET) or JSON body.
    ``headers`` may use ``${ENV_NAME}`` for secrets.
    kind='mcp': ``mcp`` is ``{"url": "https://..."}`` or ``{"command": "...", "args": [...]}``.
    ``name`` is snake_case; it's how agents refer to the source.
    """
    if not _IDENT.match(name):
        raise ModelRetry("name: lowercase letters, digits and underscores, starting with a letter")
    if kind == "http":
        if not base_url or not endpoints:
            raise ModelRetry("An http source needs base_url and at least one endpoint.")
        config: dict[str, Any] = {"base_url": base_url.rstrip("/"), "endpoints": endpoints}
        if headers:
            config["headers"] = headers
    elif kind == "mcp":
        if not mcp:
            raise ModelRetry("An mcp source needs `mcp` (url or command).")
        config = mcp
    else:
        raise ModelRetry("kind must be 'http' or 'mcp'")
    deps = ctx.deps
    with deps.session_factory() as s:
        row = s.scalars(
            select(Connector).where(Connector.project_id == deps.project.id, Connector.name == name)
        ).first()
        created = row is None
        if row is None:
            row = Connector(project_id=deps.project.id, name=name, kind=kind)
            s.add(row)
        elif row.kind == "demo":
            raise ModelRetry(f"`{name}` is a built-in demo source; choose another name.")
        row.kind, row.description, row.config, row.enabled = kind, description, config, True
        try:
            build_connector(row)
        except Exception as e:
            s.rollback()
            raise ModelRetry(f"Invalid configuration: {e}") from e
    verb = "Created" if created else "Updated"
    deps.recorder.note(f"{verb} source {name}", config=config)
    return f"{verb} source `{name}`. Now check it with `try_source`."


async def try_source(
    ctx: RunContext[AgentDeps], source: str, tool: str | None = None, args: dict[str, Any] | None = None
) -> str:
    """List a source's tools, or call one (``tool`` and ``args``) and show the start of the result."""
    deps = ctx.deps
    with deps.session_factory() as s:
        row = s.scalars(
            select(Connector).where(Connector.project_id == deps.project.id, Connector.name == source)
        ).first()
        if row is None:
            raise ModelRetry(f"No source `{source}`.")
        s.expunge(row)
    label = f"{source}.{tool}" if tool else f"List tools of {source}"
    with deps.recorder.timed("tool", label, args=args or {}) as res:
        async with ConnectorSet([row]) as cs:
            if source in cs.errors:
                res["_failed"] = True
                return f"The source failed to start: {cs.errors[source]}"
            if not tool:
                specs = cs.visible_tools(source)
                return "\n".join(
                    f"- {t.name}: {t.description} params={t.parameters.get('properties', {})}" for t in specs
                )
            try:
                result = await cs.call(source, tool, args or {}, approved=True)
            except Exception as e:
                res["_failed"] = True
                res["error"] = str(e)
                return f"Failed: {e}"
            res["result_preview"] = preview(result, 400)
    return preview(result, 4000)


async def save_agent(
    ctx: RunContext[AgentDeps],
    slug: str,
    name: str,
    goal: str,
    approach: str,
    description: str = "",
    sources: list[str] | None = None,
    schedule: str | None = None,
    findings: bool = False,
    code: bool = True,
    notes: str = "",
    reason: str = "",
) -> str:
    """Draft a new agent (or a new version of one) for the person to accept.

    ``goal``: what the person cares about, in their terms, most important first, and what good
    looks like. ``approach``: a numbered list of concrete steps naming the source tools to use.
    ``sources``: source names it may use (empty: all). ``schedule``: UTC cron, e.g. '0 8 * * *'
    for daily at 08:00, or omit to run on demand. ``findings``: report trackable issues (for
    monitoring); leave false for digests and summaries. ``code``: let it write Python to fetch
    many things at once (recommended when it needs many calls, e.g. one per item).
    """
    deps = ctx.deps
    if not _SLUG.match(slug):
        raise ModelRetry("slug: lowercase letters, digits and dashes")
    tools: list[ToolGroup] = ["sources", "knowledge"]
    if code:
        tools.append("code")
    try:
        current = deps.store.agent(slug)
    except (KeyError, DefinitionError):
        current = None
    try:
        agent = AgentDef(
            name=name,
            description=description,
            sources=sources or [],
            tools=tools,
            triggers=[Trigger(type="schedule", cron=schedule)] if schedule else [],
            output=OutputSpec(findings=findings),
            policy=current.policy if current else Policy(approach="auto_if_evals"),
            learning=current.learning if current else Learning(reflect="0 5 * * 1"),
            model=current.model if current else None,
            goal=goal.strip(),
            approach=approach.strip(),
            instructions=notes.strip(),
        )
    except Exception as e:
        raise ModelRetry(f"Invalid agent: {e}") from e
    if schedule:
        from apscheduler.triggers.cron import CronTrigger

        try:
            CronTrigger.from_crontab(schedule)
        except ValueError as e:
            raise ModelRetry(f"Invalid cron {schedule!r}: {e}") from e
    why = reason or ("New agent" if current is None else "Updated agent") + f": {name}"
    return await _propose(deps, f"agents/{slug}.md", agent.to_file(), why, "replace")


SETUP_TOOLS: list[Any] = [fetch_url, save_source, try_source, save_agent]
