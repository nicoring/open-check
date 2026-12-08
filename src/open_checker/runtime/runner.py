"""Executes flow runs (checks and training) and drill-down chats in the background."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack
from datetime import date
from typing import Any

from pydantic_ai import UsageLimits
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_core import to_jsonable_python
from pydantic_monty import AsyncMonty
from sqlalchemy import select

from ..config import Settings
from ..connectors.registry import ConnectorSet
from ..db import Database, utcnow
from ..domain import Report, TrainingResult
from ..knowledge.wiki import Wiki
from ..models import (
    ChatMessage,
    Connector,
    Conversation,
    Flow,
    InsightRecord,
    Project,
    Run,
    RunEvent,
)
from .agent import AgentDeps, Mode, build_agent, build_instructions
from .codemode import CodeSandbox
from .trace import Recorder, Step

log = logging.getLogger(__name__)

USAGE_LIMITS = UsageLimits(request_limit=40, tool_calls_limit=120)
RUN_TIMEOUT_S = 15 * 60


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
        """Runs / chat replies that were in flight when the process stopped are marked failed."""
        with self.db.session() as s:
            for run in s.scalars(select(Run).where(Run.status.in_(["queued", "running"]))):
                run.status = "failed"
                run.error = "Interrupted by a server restart."
                run.finished_at = utcnow()
            for msg in s.scalars(select(ChatMessage).where(ChatMessage.status == "pending")):
                msg.status = "error"
                msg.content = "Interrupted by a server restart. Please ask again."

    def _spawn(self, coro: Any) -> None:
        """Run ``coro`` in the background on the runtime's loop (safe to call from any thread)."""
        if self._loop is None:
            coro.close()
            raise RuntimeError("Runtime not started")

        def create() -> None:
            task = self._loop.create_task(coro)  # type: ignore[union-attr]
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        try:
            in_loop = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            in_loop = False
        if in_loop:
            create()
        else:
            self._loop.call_soon_threadsafe(create)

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

    def model_for(self, flow: Flow | None) -> str:
        return (flow.model if flow and flow.model else None) or self.settings.resolve_default_model()

    def _connector_rows(self, s: Any, project_id: int, flow: Flow | None) -> list[Connector]:
        rows = list(
            s.scalars(
                select(Connector).where(Connector.project_id == project_id, Connector.enabled.is_(True))
            )
        )
        if flow is not None and flow.connector_ids:
            allowed = set(flow.connector_ids)
            rows = [r for r in rows if r.id in allowed]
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

    # ------------------------------------------------------------------ runs

    def start_run(
        self, flow_id: int, *, kind: str = "check", trigger: str = "manual", guidance: str = ""
    ) -> int:
        with self.db.session() as s:
            flow = s.get(Flow, flow_id)
            if flow is None:
                raise ValueError(f"Flow {flow_id} not found")
            run = Run(
                flow_id=flow.id,
                project_id=flow.project_id,
                kind=kind,
                trigger=trigger,
                status="queued",
                model=self.model_for(flow),
                guidance=guidance,
            )
            s.add(run)
            s.flush()
            run_id = run.id
        self._spawn(self.execute_run(run_id))
        return run_id

    def _previous_context(self, s: Any, flow: Flow) -> str:
        """What the agent should know from earlier runs: open insights and human feedback."""
        last = s.scalars(
            select(Run)
            .where(Run.flow_id == flow.id, Run.kind == "check", Run.status == "succeeded")
            .order_by(Run.created_at.desc())
            .limit(1)
        ).first()
        lines: list[str] = []
        if last is not None:
            open_ins = s.scalars(
                select(InsightRecord).where(
                    InsightRecord.run_id == last.id, InsightRecord.state != "resolved"
                )
            ).all()
            if open_ins:
                lines.append(
                    f"## Insights reported by the previous run ({last.created_at:%Y-%m-%d %H:%M} UTC)"
                )
                for i in open_ins:
                    lines.append(f"- key=`{i.key}` [{i.severity}] {i.title}")
        fb = s.scalars(
            select(InsightRecord)
            .where(InsightRecord.flow_id == flow.id, InsightRecord.feedback.is_not(None))
            .order_by(InsightRecord.created_at.desc())
            .limit(20)
        ).all()
        if fb:
            lines.append("## Human feedback on earlier insights (take it into account)")
            for i in fb:
                note = f" — {i.feedback_note}" if i.feedback_note else ""
                lines.append(f'- key=`{i.key}` "{i.title}": {i.feedback}{note}')
        return "\n".join(lines)

    async def execute_run(self, run_id: int) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            flow = s.get(Flow, run.flow_id)
            assert flow is not None
            project = flow.project
            run.status = "running"
            run.started_at = utcnow()
            rows = self._connector_rows(s, project.id, flow)
            context = self._previous_context(s, flow) if run.kind == "check" else ""
            s.expunge(flow)
            s.expunge(project)
            kind, model, guidance = run.kind, run.model, run.guidance

        recorder = Recorder(self._event_sink(run_id))
        mode: Mode = "training" if kind == "training" else "check"
        try:
            async with ConnectorSet(rows) as cs:
                for name, err in cs.errors.items():
                    recorder.add(Step("error", f"Source {name} unavailable", {"error": err}, ok=False))
                async with CodeSandbox(
                    self.pool,
                    cs,
                    recorder,
                    timeout_s=self.settings.code_mode_timeout_s,
                    max_output_chars=self.settings.max_tool_output_chars,
                ) as sandbox:
                    wiki = Wiki(self.settings.wiki_root, project)
                    deps = AgentDeps(
                        project=project,
                        wiki=wiki,
                        connectors=cs,
                        recorder=recorder,
                        sandbox=sandbox if flow.code_mode else None,
                        session_factory=self.db.session,
                        source="training" if kind == "training" else "run",
                        source_ref=str(run_id),
                    )
                    instructions = build_instructions(
                        mode,
                        project=project,
                        flow=flow,
                        wiki=wiki,
                        connectors=cs,
                        code_mode=flow.code_mode,
                        today=self.today(),
                        context=context,
                        guidance=guidance,
                    )
                    output_type: type[Report] | type[TrainingResult] = (
                        TrainingResult if kind == "training" else Report
                    )
                    agent = build_agent(model, mode, output_type, code_mode=flow.code_mode)
                    prompt = (
                        "Explore the data sources and produce knowledge-base notes about what normal looks like."
                        if kind == "training"
                        else "Run the check now and produce the report."
                    )
                    recorder.note("Agent started", model=model, sources=sorted(cs.connectors))
                    result = await agent.run(
                        prompt,
                        deps=deps,
                        instructions=instructions,
                        usage_limits=USAGE_LIMITS,
                        timeout=RUN_TIMEOUT_S,
                    )
            usage = result.usage
            self._finish_run(
                run_id,
                project,
                flow,
                result.output,
                {
                    "requests": usage.requests,
                    "tool_calls": usage.tool_calls,
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                },
            )
        except asyncio.CancelledError:
            self._fail_run(run_id, "Cancelled.")
            raise
        except Exception as e:
            log.exception("Run %s failed", run_id)
            recorder.add(Step("error", "Run failed", {"error": f"{type(e).__name__}: {e}"}, ok=False))
            self._fail_run(run_id, f"{type(e).__name__}: {e}")

    def _fail_run(self, run_id: int, error: str) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            if run is not None:
                run.status = "failed"
                run.error = error
                run.finished_at = utcnow()

    def _finish_run(
        self,
        run_id: int,
        project: Project,
        flow: Flow,
        output: Report | TrainingResult,
        usage: dict[str, Any],
    ) -> None:
        with self.db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            project = s.merge(project, load=True)
            wiki = Wiki(self.settings.wiki_root, project)
            run.usage = usage
            source = "training" if isinstance(output, TrainingResult) else "run"
            for learning in output.learnings:
                try:
                    wiki.propose(s, learning, source=source, source_ref=str(run_id))
                except ValueError as e:  # invalid page path from the model: keep the run
                    log.warning("Dropping learning for run %s: %s", run_id, e)
            if isinstance(output, TrainingResult):
                run.training = output.model_dump(mode="json")
            else:
                run.report = output.model_dump(mode="json")
                self._record_insights(s, run, flow, output)
            run.status = "succeeded"
            run.finished_at = utcnow()

    def _record_insights(self, s: Any, run: Run, flow: Flow, report: Report) -> None:
        prev_run = s.scalars(
            select(Run)
            .where(
                Run.flow_id == flow.id,
                Run.kind == "check",
                Run.status == "succeeded",
                Run.id != run.id,
            )
            .order_by(Run.created_at.desc())
            .limit(1)
        ).first()
        previous: dict[str, InsightRecord] = {}
        if prev_run is not None:
            for rec in s.scalars(
                select(InsightRecord).where(
                    InsightRecord.run_id == prev_run.id, InsightRecord.state != "resolved"
                )
            ):
                previous[rec.key] = rec
        seen: set[str] = set()
        for ins in report.insights:
            if ins.key in seen:  # the model repeated a key; keep the first
                continue
            seen.add(ins.key)
            prev = previous.get(ins.key)
            s.add(
                InsightRecord(
                    run_id=run.id,
                    flow_id=flow.id,
                    project_id=flow.project_id,
                    key=ins.key,
                    state="ongoing" if prev else "new",
                    severity=ins.severity.value,
                    title=ins.title,
                    entity=ins.entity,
                    data=ins.model_dump(mode="json"),
                    first_seen_at=prev.first_seen_at if prev else utcnow(),
                )
            )
        for key, prev in previous.items():
            if key not in seen:
                s.add(
                    InsightRecord(
                        run_id=run.id,
                        flow_id=flow.id,
                        project_id=flow.project_id,
                        key=key,
                        state="resolved",
                        severity=prev.severity,
                        title=prev.title,
                        entity=prev.entity,
                        data=prev.data,
                        first_seen_at=prev.first_seen_at,
                    )
                )

    # ------------------------------------------------------------------ chat

    def send_message(self, conversation_id: int, content: str) -> tuple[int, int]:
        """Store the user message and start the agent reply in the background."""
        with self.db.session() as s:
            conv = s.get(Conversation, conversation_id)
            if conv is None:
                raise ValueError(f"Conversation {conversation_id} not found")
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
        self._spawn(self._answer(conversation_id, reply_id=ids[1], content=content))
        return ids

    def _chat_context(self, s: Any, conv: Conversation) -> str:
        if conv.run_id is None:
            return ""
        run = s.get(Run, conv.run_id)
        if run is None or run.report is None:
            return ""
        report = dict(run.report)
        report.pop("blocks", None)
        report.pop("learnings", None)
        txt = (
            f"## The briefing the user is looking at (run #{run.id}, {run.created_at:%Y-%m-%d %H:%M} UTC)\n"
            f"```json\n{json.dumps(report, indent=1)[:12_000]}\n```"
        )
        if conv.insight_key:
            txt += f"\n\nThe user opened this conversation from the insight with key `{conv.insight_key}`."
        return txt

    async def _answer(self, conversation_id: int, *, reply_id: int, content: str) -> None:
        recorder = Recorder()
        try:
            with self.db.session() as s:
                conv = s.get(Conversation, conversation_id)
                assert conv is not None
                project = s.get(Project, conv.project_id)
                assert project is not None
                flow = s.get(Flow, conv.flow_id) if conv.flow_id else None
                rows = self._connector_rows(s, project.id, flow)
                context = self._chat_context(s, conv)
                history = ModelMessagesTypeAdapter.validate_python(conv.history or [])
                s.expunge(project)
                if flow is not None:
                    s.expunge(flow)
            model = self.model_for(flow)
            code_mode = flow.code_mode if flow else True
            async with (
                ConnectorSet(rows) as cs,
                CodeSandbox(self.pool, cs, recorder, timeout_s=self.settings.code_mode_timeout_s) as sandbox,
            ):
                wiki = Wiki(self.settings.wiki_root, project)
                deps = AgentDeps(
                    project=project,
                    wiki=wiki,
                    connectors=cs,
                    recorder=recorder,
                    sandbox=sandbox if code_mode else None,
                    session_factory=self.db.session,
                    source="chat",
                    source_ref=str(conversation_id),
                )
                instructions = build_instructions(
                    "chat",
                    project=project,
                    flow=flow,
                    wiki=wiki,
                    connectors=cs,
                    code_mode=code_mode,
                    today=self.today(),
                    context=context,
                )
                agent = build_agent(model, "chat", str, code_mode=code_mode)
                result = await agent.run(
                    content,
                    deps=deps,
                    instructions=instructions,
                    message_history=history,
                    usage_limits=USAGE_LIMITS,
                    timeout=RUN_TIMEOUT_S,
                )
            with self.db.session() as s:
                msg = s.get(ChatMessage, reply_id)
                conv = s.get(Conversation, conversation_id)
                assert msg is not None and conv is not None
                msg.content = result.output
                msg.status = "done"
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
