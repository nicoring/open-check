"""Executes agent runs, conversations, approvals and proposal policies in the background."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date
from typing import Any

from pydantic_ai import UsageLimits
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_core import to_jsonable_python
from pydantic_monty import AsyncMonty
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..connectors.registry import ApprovalRequired, ConnectorSet
from ..db import Database, utcnow
from ..knowledge.defs import AgentDef, DefinitionError, kind_of
from ..knowledge.store import Store
from ..models import (
    ActionRequest,
    ChatMessage,
    Comment,
    Connector,
    Conversation,
    Finding,
    Project,
    Proposal,
    Run,
    RunEvent,
    Snapshot,
)
from .agent import AgentDeps, build_agent, build_instructions, resolve_panels
from .codemode import CodeSandbox
from .queries import QueryContext, QueryError
from .trace import Recorder, Step

log = logging.getLogger(__name__)

MAX_CHAIN_DEPTH = 3
CHAT_AGENT = "analyst"
POLICY_FIELD = {
    "fact": "facts",
    "rule": "rules",
    "playbook": "playbooks",
    "agent": "instructions",
    "dashboard": "dashboards",
    "query": "dashboards",
    "eval": "evals",
}


class AgentNotFound(LookupError):
    pass


class Runtime:
    """Owns the sandbox pool and background tasks. One per process."""

    def __init__(self, db: Database, settings: Settings, *, today: Callable[[], date] = date.today) -> None:
        self.db = db
        self.settings = settings
        self.today = today
        self._pool: AsyncMonty | None = None
        self._stack = AsyncExitStack()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.on_agents_changed: Callable[[int], None] | None = None
        """Called with a project id when agent definitions may have changed (scheduler resync)."""

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._pool = await self._stack.enter_async_context(
            AsyncMonty(request_timeout=self.settings.code_mode_timeout_s + 30, max_processes=4)
        )
        self._recover_interrupted()

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._stack.aclose()
        self._pool = None

    def _recover_interrupted(self) -> None:
        from ..models import EvalRun

        with self.db.session() as s:
            for run in s.scalars(select(Run).where(Run.status.in_(["queued", "running"]))):
                run.status, run.error, run.finished_at = (
                    "failed",
                    "Interrupted by a server restart.",
                    utcnow(),
                )
            for msg in s.scalars(select(ChatMessage).where(ChatMessage.status == "pending")):
                msg.status, msg.content = "error", "Interrupted by a server restart. Please ask again."
            for ev in s.scalars(select(EvalRun).where(EvalRun.status.in_(["queued", "running"]))):
                ev.status, ev.error = "failed", "Interrupted by a server restart."

    def spawn(self, coro: Any) -> None:
        """Run ``coro`` in the background on the runtime's loop (safe to call from any thread)."""
        loop = self._loop
        if loop is None:
            coro.close()
            raise RuntimeError("Runtime not started")

        def create() -> None:
            task = loop.create_task(coro)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        try:
            in_loop = asyncio.get_running_loop() is loop
        except RuntimeError:
            in_loop = False
        if in_loop:
            create()
        else:
            loop.call_soon_threadsafe(create)

    async def wait_idle(self) -> None:
        """Wait for all background work (used by tests and the CLI)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    @property
    def pool(self) -> AsyncMonty:
        if self._pool is None:
            raise RuntimeError("Runtime not started")
        return self._pool

    # ------------------------------------------------------------------ helpers

    def store(self, project: Project) -> Store:
        return Store(self.settings.workspace_root, project)

    def model_for(self, agent: AgentDef | None) -> str:
        return (agent.model if agent and agent.model else None) or self.settings.resolve_default_model()

    def connector_rows(
        self, s: Session, project_id: int, sources: list[str] | None = None
    ) -> list[Connector]:
        rows = list(
            s.scalars(
                select(Connector).where(Connector.project_id == project_id, Connector.enabled.is_(True))
            )
        )
        if sources:
            rows = [r for r in rows if r.name in set(sources)]
        for r in rows:
            s.expunge(r)
        return rows

    def _event_sink(self, run_id: int) -> Callable[[Step], None]:
        def sink(step: Step) -> None:
            with self.db.session() as s:
                s.add(
                    RunEvent(
                        run_id=run_id,
                        type=step.type,
                        title=step.title[:500],
                        data=to_jsonable_python(step.data, fallback=str),
                        duration_ms=step.duration_ms,
                        ok=step.ok,
                    )
                )

        return sink

    @asynccontextmanager
    async def query_context(
        self, project: Project, *, sources: list[str] | None = None, recorder: Recorder | None = None
    ) -> AsyncGenerator[QueryContext]:
        """Open a project's sources for running queries and dashboards outside an agent run."""
        with self.db.session() as s:
            rows = self.connector_rows(s, project.id, sources)
        async with ConnectorSet(rows) as cs:
            qc = QueryContext(
                cs, self.store(project), self.pool, recorder or Recorder(), self.settings.code_mode_timeout_s
            )
            try:
                yield qc
            finally:
                await qc.close()

    # ------------------------------------------------------------------ runs

    def start_run(
        self,
        project_id: int,
        agent_slug: str,
        *,
        trigger: str = "manual",
        input: str = "",
        parent_run_id: int | None = None,
    ) -> int:
        with self.db.session() as s:
            project = s.get(Project, project_id)
            if project is None:
                raise LookupError(f"Project {project_id} not found")
            try:
                agent = self.store(project).agent(agent_slug)
            except KeyError as e:
                raise AgentNotFound(str(e)) from e
            run = Run(
                project_id=project_id,
                agent=agent.slug,
                agent_name=agent.name,
                trigger=trigger,
                input=input,
                status="queued",
                model=self.model_for(agent),
                parent_run_id=parent_run_id,
            )
            s.add(run)
            s.flush()
            run_id = run.id
        self.spawn(self.execute_run(run_id))
        return run_id

    def _context(self, s: Session, project_id: int, agent: AgentDef) -> str:
        """What the agent should know from earlier work: open findings, feedback and comments."""
        lines: list[str] = []
        last = s.scalars(
            select(Run)
            .where(
                Run.project_id == project_id,
                Run.agent == agent.slug,
                Run.status == "succeeded",
                Run.trigger != "eval",
            )
            .order_by(Run.created_at.desc())
            .limit(1)
        ).first()
        if last is not None and agent.output.findings:
            open_f = s.scalars(
                select(Finding)
                .where(Finding.run_id == last.id, Finding.state != "resolved")
                .order_by(Finding.position)
            ).all()
            if open_f:
                lines.append(f"## Findings you reported last time ({last.created_at:%Y-%m-%d %H:%M} UTC)")
                lines += [f"- key=`{f.key}` {f.title} {f.labels}" for f in open_f]
        fb = s.scalars(
            select(Finding)
            .where(
                Finding.project_id == project_id, Finding.agent == agent.slug, Finding.feedback.is_not(None)
            )
            .order_by(Finding.created_at.desc())
            .limit(20)
        ).all()
        comments = s.scalars(
            select(Comment)
            .where(Comment.project_id == project_id, Comment.agent == agent.slug)
            .order_by(Comment.created_at.desc())
            .limit(20)
        ).all()
        if fb or comments:
            lines.append("## Recent feedback from the team on your work (take it into account)")
            for f in fb:
                note = f" — {f.feedback_note}" if f.feedback_note else ""
                lines.append(f'- finding `{f.key}` "{f.title}": {f.feedback}{note}')
            for c in comments:
                quote = f' on "{c.quote[:200]}"' if c.quote else ""
                lines.append(f"- {c.kind}{quote}: {c.body}")
        return "\n".join(lines)

    async def execute_run(
        self,
        run_id: int,
        *,
        overrides: dict[str, str | None] | None = None,
        snapshot: dict[str, Any] | None = None,
        today: date | None = None,
        dry_run: bool = False,
    ) -> None:
        recorder = Recorder(self._event_sink(run_id))
        try:
            with self.db.session() as s:
                run = s.get(Run, run_id)
                assert run is not None
                project = s.get(Project, run.project_id)
                assert project is not None
                store = self.store(project).with_overrides(overrides or {})
                agent = store.agent(run.agent)
                run.status, run.started_at = "running", utcnow()
                rows = self.connector_rows(s, project.id, agent.sources)
                context = "" if dry_run else self._context(s, project.id, agent)
                depth = self._depth(s, run)
                if run.input:
                    context += f"\n\n## Input for this run (trigger: {run.trigger})\n{run.input}"
                s.expunge(project)
                model, prompt = run.model, run.input or "Run now."
            await self._run_agent(
                run_id,
                project,
                store,
                agent,
                rows,
                recorder,
                model,
                prompt,
                context,
                snapshot,
                today or self.today(),
                dry_run,
                depth,
            )
        except asyncio.CancelledError:
            self._fail_run(run_id, "Cancelled.")
            raise
        except Exception as e:
            log.exception("Run %s failed", run_id)
            recorder.add(Step("error", "Run failed", {"error": f"{type(e).__name__}: {e}"}, ok=False))
            self._fail_run(run_id, f"{type(e).__name__}: {e}")

    async def _run_agent(
        self,
        run_id: int,
        project: Project,
        store: Store,
        agent: AgentDef,
        rows: list[Connector],
        recorder: Recorder,
        model: str,
        prompt: str,
        context: str,
        snapshot: dict[str, Any] | None,
        today: date,
        dry_run: bool,
        depth: int,
    ) -> None:
        async with ConnectorSet(rows, replay=snapshot) as cs:
            for name, err in cs.errors.items():
                recorder.add(Step("error", f"Source {name} unavailable", {"error": err}, ok=False))
            qc = QueryContext(cs, store, self.pool, recorder, self.settings.code_mode_timeout_s)
            deps = AgentDeps(
                project=project,
                agent=agent,
                store=store,
                connectors=cs,
                queries=qc,
                recorder=recorder,
                session_factory=self.db.session,
                hooks=self,
                today=today,
                run_id=run_id,
                source="run",
                source_ref=str(run_id),
                dry_run=dry_run,
                depth=depth,
            )
            sandbox_cm = (
                CodeSandbox(
                    self.pool,
                    cs,
                    recorder,
                    timeout_s=self.settings.code_mode_timeout_s,
                    max_output_chars=self.settings.max_tool_output_chars,
                    extra_modules=self._code_modules(qc, store) if "dashboards" in agent.tools else None,
                    on_approval=lambda req: self._approve_async(deps, req),
                )
                if "code" in agent.tools
                else None
            )
            try:
                if sandbox_cm is not None:
                    deps.sandbox = await sandbox_cm.__aenter__()
                instructions = build_instructions(deps, context=context)
                pa = build_agent(model, agent)
                recorder.note("Agent started", model=model, sources=sorted(cs.connectors))
                result = await pa.run(
                    prompt,
                    deps=deps,
                    instructions=instructions,
                    usage_limits=UsageLimits(
                        request_limit=agent.limits.requests, tool_calls_limit=agent.limits.tool_calls
                    ),
                    timeout=agent.limits.minutes * 60,
                )
                panels = await resolve_panels(qc, result.output.document)
                misses = cs.replay_misses()
                if misses:
                    recorder.note(f"{len(misses)} call(s) were not in the snapshot", calls=misses[:20])
            finally:
                await qc.close()
                if sandbox_cm is not None:
                    await sandbox_cm.__aexit__(None, None, None)
            u = result.usage
            usage = {
                "requests": u.requests,
                "tool_calls": u.tool_calls,
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "source_calls": len(cs.calls),
            }
            calls, catalog = cs.calls, cs.catalog()
        self._finish_run(
            run_id, agent, result.output, panels, usage, calls if snapshot is None else [], catalog, today
        )
        if not dry_run:
            self._chain(project, store, agent, run_id)

    def _code_modules(self, qc: QueryContext, store: Store) -> dict[str, dict[str, Any]]:
        async def run(slug: str, variables: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            rendered = await qc.dashboard(store.dashboard(slug), variables or {})
            out = []
            for p in rendered["panels"]:
                rows: list[dict[str, Any]] = []
                for f in p["frames"][:1]:
                    names = [fl["name"] for fl in f["fields"]]
                    n = len(f["fields"][0]["values"]) if f["fields"] else 0
                    rows = [{k: f["fields"][j]["values"][i] for j, k in enumerate(names)} for i in range(n)]
                out.append(
                    {
                        "title": p["spec"].get("title", ""),
                        "viz": p["spec"].get("viz"),
                        "rows": rows,
                        "error": p["error"],
                    }
                )
            return out

        async def options(slug: str, variable: str) -> list[dict[str, Any]]:
            dash = store.dashboard(slug)
            var = next((v for v in dash.variables if v.name == variable), None)
            if var is None:
                raise QueryError(f"No variable {variable!r} on {slug!r}")
            return await qc.variable_options(var, {})

        return {"dashboards": {"run": run, "options": options}}

    def _depth(self, s: Session, run: Run) -> int:
        depth, parent = 0, run.parent_run_id
        while parent is not None and depth <= MAX_CHAIN_DEPTH:
            depth += 1
            p = s.get(Run, parent)
            parent = p.parent_run_id if p else None
        return depth

    def _fail_run(self, run_id: int, error: str) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is not None:
                run.status, run.error, run.finished_at = "failed", error, utcnow()

    def _finish_run(
        self,
        run_id: int,
        agent: AgentDef,
        output: Any,
        panels: list[dict[str, Any]],
        usage: dict[str, Any],
        calls: list[dict[str, Any]],
        catalog: dict[str, Any],
        today: date,
    ) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            run.document = output.document
            run.data = to_jsonable_python(getattr(output, "data", None), fallback=str)
            run.panels = to_jsonable_python(panels, fallback=str)
            run.usage = usage
            if agent.output.findings:
                self._record_findings(s, run, list(getattr(output, "findings", [])))
            if calls:
                s.add(
                    Snapshot(
                        project_id=run.project_id,
                        run_id=run.id,
                        taken_on=today.isoformat(),
                        catalog=catalog,
                        calls=to_jsonable_python(calls, fallback=str),
                    )
                )
            run.status, run.finished_at = "succeeded", utcnow()

    def _record_findings(self, s: Session, run: Run, findings: list[Any]) -> None:
        previous: dict[str, Finding] = {}
        if run.trigger != "eval":
            prev_run = s.scalars(
                select(Run)
                .where(
                    Run.project_id == run.project_id,
                    Run.agent == run.agent,
                    Run.status == "succeeded",
                    Run.trigger != "eval",
                    Run.id != run.id,
                )
                .order_by(Run.created_at.desc())
                .limit(1)
            ).first()
            if prev_run is not None:
                for f in s.scalars(
                    select(Finding).where(Finding.run_id == prev_run.id, Finding.state != "resolved")
                ):
                    previous[f.key] = f
        seen: set[str] = set()
        for pos, item in enumerate(findings):
            if item.key in seen:
                continue
            seen.add(item.key)
            prev = previous.get(item.key)
            s.add(
                Finding(
                    run_id=run.id,
                    project_id=run.project_id,
                    agent=run.agent,
                    key=item.key,
                    position=pos,
                    state="ongoing" if prev else "new",
                    title=item.title,
                    labels=[lbl.lower() for lbl in item.labels],
                    entity=item.entity,
                    data=item.model_dump(mode="json"),
                    first_seen_at=prev.first_seen_at if prev else utcnow(),
                )
            )
        for key, prev in previous.items():
            if key not in seen:
                s.add(
                    Finding(
                        run_id=run.id,
                        project_id=run.project_id,
                        agent=run.agent,
                        key=key,
                        position=1000 + prev.position,
                        state="resolved",
                        title=prev.title,
                        labels=prev.labels,
                        entity=prev.entity,
                        data=prev.data,
                        first_seen_at=prev.first_seen_at,
                    )
                )

    # ------------------------------------------------------------------ chaining

    def _chain(self, project: Project, store: Store, agent: AgentDef, run_id: int) -> None:
        agents, _ = store.agents()
        followers = [
            (a, t)
            for a in agents
            if a.enabled
            for t in a.triggers
            if t.type == "agent" and t.agent == agent.slug
        ]
        if not followers:
            return
        with self.db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            if self._depth(s, run) >= MAX_CHAIN_DEPTH:
                log.warning("Not chaining from run %s: maximum depth reached", run_id)
                return
            findings = s.scalars(
                select(Finding)
                .where(Finding.run_id == run_id, Finding.state != "resolved")
                .order_by(Finding.position)
            ).all()
            doc = run.document or ""
            items = [(f.labels, f.data) for f in findings]
        for follower, trig in followers:
            matching = [d for labels, d in items if trig.when is None or trig.when.lower() in labels]
            if trig.when is not None and not matching:
                continue
            payload = f"Output of `{agent.slug}` (run {run_id}):\n\n{doc}"
            if matching:
                payload += "\n\nFindings:\n```json\n" + json.dumps(matching, indent=1)[:15_000] + "\n```"
            self.start_run(project.id, follower.slug, trigger="agent", input=payload, parent_run_id=run_id)

    # ------------------------------------------------------------------ hooks used by agent tools

    async def run_child(self, deps: AgentDeps, slug: str, input: str) -> str:
        from pydantic_ai import ModelRetry

        if deps.depth >= MAX_CHAIN_DEPTH:
            raise ModelRetry("Too many nested agent runs.")
        if deps.dry_run:
            deps.recorder.note(f"Would hand over to agent {slug} (eval run)", input=input)
            return f"(Evaluation run: agent {slug} was not actually run.)"
        try:
            child = self.start_run(
                deps.project.id, slug, trigger="agent", input=input, parent_run_id=deps.run_id
            )
        except AgentNotFound as e:
            raise ModelRetry(str(e)) from e
        with deps.recorder.timed("agent", f"Hand over to {slug}", run_id=child):
            while True:
                await asyncio.sleep(0.2)
                with self.db.session() as s:
                    r = s.get(Run, child)
                    assert r is not None
                    if r.status in ("succeeded", "failed"):
                        status, doc, err = r.status, r.document, r.error
                        break
        if status == "failed":
            return f"Agent {slug} failed: {err}"
        return f"Agent {slug} (run {child}) answered:\n\n{doc}"

    def request_approval(self, deps: AgentDeps, req: ApprovalRequired, reason: str) -> str:
        if deps.dry_run:
            return f"(Evaluation run: {req.source}.{req.tool} needs approval; it was not requested.)"
        with self.db.session() as s:
            a = ActionRequest(
                project_id=deps.project.id,
                run_id=deps.run_id,
                agent=deps.agent.slug,
                source=req.source,
                tool=req.tool,
                args=to_jsonable_python(req.call_args, fallback=str),
                reason=reason,
            )
            s.add(a)
            s.flush()
            aid = a.id
        deps.recorder.note(
            f"Requested approval for {req.source}.{req.tool}",
            action_id=aid,
            args=req.call_args,
            reason=reason,
        )
        return (
            f"{req.source}.{req.tool} needs human approval; request #{aid} is waiting for a human. "
            "It has NOT been executed. Mention it in your output."
        )

    async def _approve_async(self, deps: AgentDeps, req: ApprovalRequired) -> str:
        return self.request_approval(deps, req, "requested from code")

    async def execute_action(self, action_id: int) -> None:
        """Run an approved action request."""
        with self.db.session() as s:
            a = s.get(ActionRequest, action_id)
            assert a is not None
            rows = self.connector_rows(s, a.project_id, [a.source])
            source, tool, args = a.source, a.tool, a.args
        try:
            async with ConnectorSet(rows) as cs:
                result = await cs.call(source, tool, args, approved=True)
            status, payload = "approved", {"value": to_jsonable_python(result, fallback=str)}
        except Exception as e:
            status, payload = "failed", {"error": f"{type(e).__name__}: {e}"}
        with self.db.session() as s:
            a = s.get(ActionRequest, action_id)
            assert a is not None
            a.status, a.result, a.resolved_at = status, payload, utcnow()

    # ------------------------------------------------------------------ proposals & policy

    def on_proposal(self, proposal_id: int) -> str:
        """Apply the proposing agent's policy. Returns a sentence for the agent."""
        with self.db.session() as s:
            p = s.get(Proposal, proposal_id)
            assert p is not None
            project = s.get(Project, p.project_id)
            assert project is not None
            store = self.store(project)
            kind = kind_of(p.path)
            autonomy = "suggest"
            if p.agent:
                try:
                    agent = store.agent(p.agent)
                    own_file = kind != "agent" or p.path == f"agents/{p.agent}.md"
                    if own_file:
                        autonomy = getattr(agent.policy, POLICY_FIELD[kind])
                except (KeyError, DefinitionError):
                    pass
            if autonomy == "auto":
                store.accept(s, p, resolution="auto-applied (policy)")
                applied = True
            else:
                applied = False
            path, pid = p.path, p.project_id
        if applied:
            if kind == "agent" and self.on_agents_changed:
                self.on_agents_changed(pid)
            return f"Applied the change to {path} (your policy allows it)."
        if autonomy == "auto_if_evals":
            from .evals import start_eval

            start_eval(self, pid, proposal_id=proposal_id, auto_apply=True)
            return f"Proposed a change to {path}; it will be applied if the evaluation cases don't regress."
        return f"Proposed a change to {path}; it will be applied once a human approves it."

    # ------------------------------------------------------------------ conversations

    def chat_agent_for(self, project: Project, preferred: str | None) -> str:
        store = self.store(project)
        for slug in (preferred, CHAT_AGENT):
            if not slug:
                continue
            try:
                a = store.agent(slug)
            except (KeyError, DefinitionError):
                continue
            if "knowledge" in a.tools or slug == CHAT_AGENT:
                return slug
        agents, _ = store.agents()
        if not agents:
            raise AgentNotFound("This project has no agents; create one first.")
        return agents[0].slug

    def send_message(self, conversation_id: int, content: str) -> tuple[int, int]:
        """Store the user message and start the agent reply in the background."""
        with self.db.session() as s:
            conv = s.get(Conversation, conversation_id)
            if conv is None:
                raise LookupError(f"Conversation {conversation_id} not found")
            if s.scalars(
                select(ChatMessage).where(
                    ChatMessage.conversation_id == conversation_id, ChatMessage.status == "pending"
                )
            ).first():
                raise RuntimeError("The agent is still answering the previous message.")
            user = ChatMessage(conversation_id=conversation_id, role="user", content=content)
            reply = ChatMessage(
                conversation_id=conversation_id, role="assistant", content="", status="pending"
            )
            s.add_all([user, reply])
            s.flush()
            ids = (user.id, reply.id)
        self.spawn(self._answer(conversation_id, reply_id=ids[1], content=content))
        return ids

    def _chat_context(self, s: Session, conv: Conversation) -> str:
        parts = [
            "## Conversation\nYou are talking with a member of the team about the work in this workspace. Answer "
            "concisely, investigate with your tools when needed, and cite numbers and sources. When they correct "
            "you or share durable context, propose it with `propose_change` (a fact, a rule, or a change to a "
            "playbook or agent's instructions — whichever fits best)."
        ]
        if conv.run_id is not None:
            run = s.get(Run, conv.run_id)
            if run is not None:
                parts.append(
                    f"## The output they are looking at (run {run.id} of `{run.agent}`, {run.created_at:%Y-%m-%d %H:%M} UTC)\n"
                    + (run.document or "")[:12_000]
                )
                fs = s.scalars(
                    select(Finding).where(Finding.run_id == run.id).order_by(Finding.position)
                ).all()
                if fs:
                    parts.append(
                        "Findings:\n"
                        + "\n".join(
                            f"- `{f.key}` [{f.state}] {f.title}: {f.data.get('summary', '')}" for f in fs
                        )
                    )
        if conv.finding_key:
            parts.append(f"They opened this conversation from the finding `{conv.finding_key}`.")
        return "\n\n".join(parts)

    async def _answer(self, conversation_id: int, *, reply_id: int, content: str) -> None:
        recorder = Recorder()
        try:
            with self.db.session() as s:
                conv = s.get(Conversation, conversation_id)
                assert conv is not None
                project = s.get(Project, conv.project_id)
                assert project is not None
                store = self.store(project)
                agent = store.agent(conv.agent)
                rows = self.connector_rows(s, project.id, agent.sources)
                context = self._chat_context(s, conv)
                history = ModelMessagesTypeAdapter.validate_python(conv.history or [])
                s.expunge(project)
            model = self.model_for(agent)
            async with ConnectorSet(rows) as cs:
                qc = QueryContext(cs, store, self.pool, recorder, self.settings.code_mode_timeout_s)
                deps = AgentDeps(
                    project=project,
                    agent=agent,
                    store=store,
                    connectors=cs,
                    queries=qc,
                    recorder=recorder,
                    session_factory=self.db.session,
                    hooks=self,
                    today=self.today(),
                    source="chat",
                    source_ref=str(conversation_id),
                )
                async with CodeSandbox(
                    self.pool,
                    cs,
                    recorder,
                    timeout_s=self.settings.code_mode_timeout_s,
                    extra_modules=self._code_modules(qc, store) if "dashboards" in agent.tools else None,
                    on_approval=lambda req: self._approve_async(deps, req),
                ) as sandbox:
                    deps.sandbox = sandbox if "code" in agent.tools else None
                    pa = build_agent(model, agent, chat=True)
                    result = await pa.run(
                        content,
                        deps=deps,
                        instructions=build_instructions(deps, context=context),
                        message_history=history,
                        usage_limits=UsageLimits(
                            request_limit=agent.limits.requests, tool_calls_limit=agent.limits.tool_calls
                        ),
                        timeout=agent.limits.minutes * 60,
                    )
                await qc.close()
            with self.db.session() as s:
                msg = s.get(ChatMessage, reply_id)
                conv = s.get(Conversation, conversation_id)
                assert msg is not None and conv is not None
                msg.content, msg.status = result.output, "done"
                msg.steps = [st.as_dict() for st in recorder.steps]
                conv.history = to_jsonable_python(result.all_messages(), fallback=str)
        except Exception as e:
            log.exception("Chat reply failed")
            with self.db.session() as s:
                msg = s.get(ChatMessage, reply_id)
                if msg is not None:
                    msg.status = "error"
                    msg.content = f"Sorry, something went wrong: {type(e).__name__}: {e}"
                    msg.steps = [st.as_dict() for st in recorder.steps]

    def start_conversation(
        self,
        project: Project,
        *,
        agent: str | None,
        title: str,
        run_id: int | None = None,
        finding_key: str | None = None,
        message: str | None = None,
    ) -> int:
        slug = self.chat_agent_for(project, agent)
        with self.db.session() as s:
            conv = Conversation(
                project_id=project.id, agent=slug, run_id=run_id, finding_key=finding_key, title=title[:300]
            )
            s.add(conv)
            s.flush()
            cid = conv.id
        if message:
            self.send_message(cid, message)
        return cid

    def add_comment(
        self,
        project: Project,
        *,
        target_type: str,
        target_id: str,
        body: str,
        kind: str,
        quote: str = "",
        run_id: int | None = None,
    ) -> int:
        """Store a comment. Questions open a conversation; corrections are turned into proposals by an agent."""
        agent_slug: str | None = None
        if run_id is not None:
            with self.db.session() as s:
                run = s.get(Run, run_id)
                agent_slug = run.agent if run else None
        conv_id = None
        if kind in ("question", "correction"):
            quoted = f"About this passage:\n> {quote.strip()}\n\n" if quote.strip() else ""
            if kind == "question":
                msg = f"{quoted}{body}"
            else:
                msg = (
                    f"{quoted}Correction: {body}\n\nPlease persist this so future runs get it right: propose the "
                    "fitting change (a fact, a rule, or an edit to a playbook or the agent's instructions) and tell "
                    "me briefly what you proposed."
                )
            conv_id = self.start_conversation(
                project,
                agent=agent_slug,
                title=(("Correction: " if kind == "correction" else "") + body)[:120],
                run_id=run_id,
                finding_key=target_id if target_type == "finding" else None,
                message=msg,
            )
        with self.db.session() as s:
            c = Comment(
                project_id=project.id,
                target_type=target_type,
                target_id=target_id,
                run_id=run_id,
                agent=agent_slug,
                quote=quote,
                body=body,
                kind=kind,
                conversation_id=conv_id,
            )
            s.add(c)
            s.flush()
            return c.id
