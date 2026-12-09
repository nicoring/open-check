"""Evaluations: test cases that judge whether an agent (or a proposed change to it) does the right thing.

A case runs an agent on recorded source data (a snapshot) or live sources, then grades the
output against expectations. Deterministic checks are used where possible; ``judge``
expectations ask an LLM. To evaluate a proposal, every affected case runs twice: with the
current files and with the proposed change applied in an overlay (nothing is written).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from pydantic_ai import Agent
from sqlalchemy import select

from ..config import DEMO_MODEL
from ..db import utcnow
from ..knowledge.defs import DefinitionError, EvalCaseDef, Expectation, kind_of
from ..knowledge.store import Store
from ..models import EvalRun, Finding, Project, Proposal, Run, RunEvent, Snapshot

if TYPE_CHECKING:
    from .runner import Runtime

log = logging.getLogger(__name__)
MAX_PARALLEL = 3


class Verdict(BaseModel):
    passed: bool
    reason: str


def affected_cases(store: Store, path: str) -> list[EvalCaseDef]:
    """Which cases a change to ``path`` could affect."""
    cases, _ = store.eval_cases()
    if kind_of(path) == "agent":
        slug = path.rsplit("/", 1)[-1][:-3]
        return [c for c in cases if c.agent == slug]
    if kind_of(path) == "eval":
        return [c for c in cases if c.path == path]
    return cases


def start_eval(
    runtime: Runtime,
    project_id: int,
    *,
    cases: list[str] | None = None,
    proposal_id: int | None = None,
    auto_apply: bool = False,
) -> int:
    with runtime.db.session() as s:
        project = s.get(Project, project_id)
        assert project is not None
        store = runtime.store(project)
        if proposal_id is not None:
            proposal = s.get(Proposal, proposal_id)
            assert proposal is not None
            selected = affected_cases(store, proposal.path)
            if kind_of(proposal.path) == "eval":
                # a proposed new / changed case: evaluate the proposed version itself
                selected = []
                paths = [proposal.path]
            else:
                paths = [c.path for c in selected]
        else:
            all_cases, _ = store.eval_cases()
            paths = [c.path for c in all_cases if cases is None or c.path in cases]
        ev = EvalRun(project_id=project_id, proposal_id=proposal_id, cases=paths, status="queued")
        s.add(ev)
        s.flush()
        eid = ev.id
        if proposal_id is not None:
            p = s.get(Proposal, proposal_id)
            assert p is not None
            p.eval_run_id = eid
    runtime.spawn(_execute(runtime, eid, auto_apply=auto_apply))
    return eid


async def _execute(runtime: Runtime, eval_id: int, *, auto_apply: bool) -> None:
    try:
        with runtime.db.session() as s:
            ev = s.get(EvalRun, eval_id)
            assert ev is not None
            ev.status = "running"
            project = s.get(Project, ev.project_id)
            assert project is not None
            s.expunge(project)
            proposal = s.get(Proposal, ev.proposal_id) if ev.proposal_id else None
            overlay: dict[str, str | None] | None = None
            if proposal is not None:
                _, after = runtime.store(project).apply_change(proposal.path, proposal.content, proposal.mode)
                overlay = {proposal.path: None if proposal.mode == "delete" else after}
            case_paths = list(ev.cases)
        store = runtime.store(project)
        variants: list[tuple[str, dict[str, str | None] | None]] = [("current", None)]
        if overlay is not None:
            variants.append(("proposed", overlay))
        sem = asyncio.Semaphore(MAX_PARALLEL)
        jobs = []
        for path in case_paths:
            for name, ov in variants:
                view = store.with_overrides(ov or {})
                text = view.read(path)
                if text is None:  # e.g. a new case that only exists in the proposal
                    continue
                try:
                    from ..knowledge.defs import parse_eval

                    case = parse_eval(path, text)
                except DefinitionError as e:
                    jobs.append(_failed_case(path, name, str(e)))
                    continue
                jobs.append(_run_case(runtime, sem, project, eval_id, case, name, ov))
        results = list(await asyncio.gather(*jobs))
        summary = _summarize(results, has_proposal=overlay is not None)
        with runtime.db.session() as s:
            ev = s.get(EvalRun, eval_id)
            assert ev is not None
            ev.results, ev.summary, ev.status, ev.finished_at = results, summary, "done", utcnow()
            if auto_apply and ev.proposal_id is not None:
                p = s.get(Proposal, ev.proposal_id)
                if p is not None and p.status == "pending":
                    if summary.get("total", 0) == 0:
                        p.resolution = "needs review: no eval cases cover this change"
                    elif summary.get("regressions"):
                        p.resolution = f"needs review: {len(summary['regressions'])} case(s) regressed"
                    else:
                        runtime.store(project).accept(s, p, resolution="auto-applied (evals passed)")
                        if kind_of(p.path) == "agent" and runtime.on_agents_changed:
                            runtime.on_agents_changed(project.id)
    except Exception as e:
        log.exception("Eval run %s failed", eval_id)
        with runtime.db.session() as s:
            ev = s.get(EvalRun, eval_id)
            if ev is not None:
                ev.status, ev.error, ev.finished_at = "failed", f"{type(e).__name__}: {e}", utcnow()


async def _failed_case(path: str, variant: str, error: str) -> dict[str, Any]:
    return {"case": path, "variant": variant, "run_id": None, "passed": False, "error": error, "checks": []}


async def _run_case(
    runtime: Runtime,
    sem: asyncio.Semaphore,
    project: Project,
    eval_id: int,
    case: EvalCaseDef,
    variant: str,
    overlay: dict[str, str | None] | None,
) -> dict[str, Any]:
    async with sem:
        store = runtime.store(project).with_overrides(overlay or {})
        try:
            agent = store.agent(case.agent)
        except (KeyError, DefinitionError) as e:
            return await _failed_case(case.path, variant, f"Agent {case.agent!r}: {e}")
        snapshot: dict[str, Any] | None = None
        today: date | None = None
        with runtime.db.session() as s:
            if case.snapshot is not None:
                snap = s.get(Snapshot, case.snapshot)
                if snap is None or snap.project_id != project.id:
                    return await _failed_case(case.path, variant, f"Snapshot {case.snapshot} not found")
                snapshot = {"catalog": snap.catalog, "calls": snap.calls}
                today = date.fromisoformat(snap.taken_on)
            run = Run(
                project_id=project.id,
                agent=agent.slug,
                agent_name=agent.name,
                trigger="eval",
                input=case.input,
                status="queued",
                model=runtime.model_for(agent),
                eval_run_id=eval_id,
            )
            s.add(run)
            s.flush()
            run_id = run.id
        await runtime.execute_run(run_id, overrides=overlay, snapshot=snapshot, today=today, dry_run=True)
        checks, passed, error = await grade(runtime, run_id, case)
        return {
            "case": case.path,
            "title": case.title,
            "agent": case.agent,
            "variant": variant,
            "run_id": run_id,
            "passed": passed,
            "error": error,
            "checks": checks,
        }


def _output_text(s: Any, run: Run) -> tuple[str, list[Finding]]:
    findings = list(s.scalars(select(Finding).where(Finding.run_id == run.id, Finding.state != "resolved")))
    text = (
        (run.document or "")
        + "\n"
        + "\n".join(f"{f.key} {f.title} {f.entity or ''} {f.data.get('summary', '')}" for f in findings)
    )
    if run.data:
        import json

        text += "\n" + json.dumps(run.data)
    return text, findings


async def grade(
    runtime: Runtime, run_id: int, case: EvalCaseDef
) -> tuple[list[dict[str, Any]], bool | None, str | None]:
    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        assert run is not None
        if run.status != "succeeded":
            return [], False, run.error or "The run failed"
        text, findings = _output_text(s, run)
        tool_calls = len(
            s.scalars(select(RunEvent.id).where(RunEvent.run_id == run_id, RunEvent.type == "tool")).all()
        )
        model = run.model
    low = text.lower()
    checks = []
    for exp in case.expect:
        passed, detail = await _check(runtime, exp, low, text, findings, tool_calls, model, case)
        checks.append({"expectation": exp.describe(), "passed": passed, "detail": detail})
    graded = [c for c in checks if c["passed"] is not None]
    if not graded:  # everything was skipped (e.g. only judge checks with the demo model)
        return checks, None, None
    return checks, all(c["passed"] for c in graded), None


def _finding_match(findings: list[Finding], needle: str) -> list[Finding]:
    n = needle.lower()
    return [
        f for f in findings if n in f.key.lower() or n in f.title.lower() or n in (f.entity or "").lower()
    ]


async def _check(
    runtime: Runtime,
    exp: Expectation,
    low: str,
    text: str,
    findings: list[Finding],
    tool_calls: int,
    model: str,
    case: EvalCaseDef,
) -> tuple[bool | None, str]:
    if exp.finding is not None:
        m = _finding_match(findings, exp.finding)
        return bool(
            m
        ), f"matched: {', '.join(f.key for f in m)}" if m else f"no finding about {exp.finding!r}"
    if exp.no_finding is not None:
        m = _finding_match(findings, exp.no_finding)
        return not m, f"unexpected: {', '.join(f.key for f in m)}" if m else "none reported"
    if exp.mentions is not None:
        ok = exp.mentions.lower() in low
        return ok, "mentioned" if ok else "not mentioned"
    if exp.not_mentions is not None:
        ok = exp.not_mentions.lower() not in low
        return ok, "not mentioned" if ok else "mentioned"
    if exp.max_tool_calls is not None:
        return tool_calls <= exp.max_tool_calls, f"{tool_calls} tool calls"
    assert exp.judge is not None
    if model == DEMO_MODEL:
        return None, "skipped: the offline demo model can't judge; configure a real model"
    judge: Agent[None, Verdict] = Agent(
        runtime.models.build(model),
        output_type=Verdict,
        instructions=(
            "You grade the output of an AI agent against one expectation written by its team. Be strict and "
            "literal: passed=true only if the output clearly satisfies the expectation. Give a one-sentence reason."
        ),
    )
    try:
        res = await judge.run(
            f"Task given to the agent: {case.input or '(its regular run)'}\n\nExpectation: {exp.judge}\n\n"
            f"Agent output:\n<output>\n{text[:30_000]}\n</output>"
        )
    except Exception as e:  # the judge failing must not fail the whole evaluation
        return None, f"judge error: {type(e).__name__}: {e}"
    return res.output.passed, res.output.reason


def _summarize(results: list[dict[str, Any]], *, has_proposal: bool) -> dict[str, Any]:
    by_case: dict[str, dict[str, bool]] = {}
    for r in results:
        by_case.setdefault(r["case"], {})[r["variant"]] = r["passed"]
    out: dict[str, Any] = {"total": len(by_case)}
    for variant in ("current", "proposed") if has_proposal else ("current",):
        out[variant] = sum(1 for v in by_case.values() if v.get(variant))
    if has_proposal:
        out["regressions"] = [c for c, v in by_case.items() if v.get("current") and not v.get("proposed")]
        out["improvements"] = [c for c, v in by_case.items() if not v.get("current") and v.get("proposed")]
    return out


def case_from_run(
    runtime: Runtime,
    project: Project,
    run_id: int,
    *,
    title: str,
    expect: list[dict[str, Any]],
    input: str | None = None,
) -> str:
    """Write an eval case that replays a run's recorded data. Returns its path."""
    from ..knowledge.defs import eval_case_to_file
    from ..knowledge.store import normalize_path

    with runtime.db.session() as s:
        run = s.get(Run, run_id)
        if run is None or run.project_id != project.id:
            raise LookupError(f"Run {run_id} not found")
        snap = s.scalars(select(Snapshot).where(Snapshot.run_id == run_id)).first()
        case = EvalCaseDef.model_validate(
            {
                "title": title,
                "input": run.input if input is None else input,
                "snapshot": snap.id if snap else None,
                "expect": expect,
                "description": f"Created from run {run_id} ({run.created_at:%Y-%m-%d}).",
            }
        )
        store = runtime.store(project)
        base = normalize_path(f"evals/{run.agent}/{title}")[:-3]
        path, n = f"{base}.yaml", 2
        while store.read(path) is not None:
            path, n = f"{base}-{n}.yaml", n + 1
        store.write(s, path, eval_case_to_file(case), author="user", reason=f"Test case from run {run_id}")
    return path
