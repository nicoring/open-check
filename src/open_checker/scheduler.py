"""Cron triggers and reflection schedules of agents (in-process, APScheduler, UTC).

Schedules come from the agents' definition files, so the scheduler re-reads a project's agents
whenever they change through the app, and every few minutes to pick up edits made on disk.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from .db import Database
from .models import Project
from .runtime.runner import Runtime

log = logging.getLogger(__name__)
RESYNC_MINUTES = 5


def validate_cron(expr: str) -> None:
    """Raise ValueError if ``expr`` is not a 5-field crontab expression."""
    CronTrigger.from_crontab(expr)


class AgentScheduler:
    def __init__(self, db: Database, runtime: Runtime, *, enabled: bool = True) -> None:
        self.db = db
        self.runtime = runtime
        self.enabled = enabled
        self._sched = AsyncIOScheduler(timezone="UTC")
        self._schedules: dict[str, str] = {}

    @property
    def running(self) -> bool:
        return self.enabled and self._sched.running

    def start(self) -> None:
        if not self.enabled:
            return
        self._sched.start()
        self._sched.add_job(
            self.sync_all, IntervalTrigger(minutes=RESYNC_MINUTES), id="resync", coalesce=True
        )
        self.sync_all()

    def shutdown(self) -> None:
        if self._sched.running:
            self._sched.shutdown(wait=False)

    def sync_all(self) -> None:
        with self.db.session() as s:
            ids = list(s.scalars(select(Project.id)))
        for pid in ids:
            self.sync_project(pid)

    def sync_project(self, project_id: int) -> None:
        if not self.running:
            return
        with self.db.session() as s:
            project = s.get(Project, project_id)
            if project is None:
                self._remove_where(lambda job_id: job_id.startswith(f"{project_id}/"))
                return
            agents, _ = self.runtime.store(project).agents()
        wanted: dict[str, tuple[str, str, str]] = {}
        for a in agents:
            if a.enabled:
                for i, t in enumerate(a.triggers):
                    if t.type == "schedule" and t.cron:
                        wanted[f"{project_id}/{a.slug}/{i}"] = (a.slug, t.cron, "schedule")
                if a.learning.reflect:
                    wanted[f"{project_id}/{a.slug}/reflect"] = (a.slug, a.learning.reflect, "reflect")
        self._remove_where(lambda job_id: job_id.startswith(f"{project_id}/") and job_id not in wanted)
        for job_id, (slug, cron, trigger) in wanted.items():
            if self._schedules.get(job_id) == cron and self._sched.get_job(job_id):
                continue
            try:
                self._sched.add_job(
                    self._fire,
                    CronTrigger.from_crontab(cron, timezone="UTC"),
                    id=job_id,
                    args=[project_id, slug, trigger],
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=3600,
                )
                self._schedules[job_id] = cron
            except ValueError:
                log.warning("Invalid schedule for agent %s: %r", slug, cron)

    def _remove_where(self, pred: Callable[[str], bool]) -> None:
        for job in self._sched.get_jobs():
            if job.id != "resync" and pred(job.id):
                self._sched.remove_job(job.id)
                self._schedules.pop(job.id, None)

    def next_run(self, project_id: int, slug: str, *, reflect: bool = False) -> datetime | None:
        if not self.running:
            return None
        times = [
            j.next_run_time
            for j in self._sched.get_jobs()
            if j.id.startswith(f"{project_id}/{slug}/")
            and j.id.endswith("/reflect") == reflect
            and j.next_run_time is not None
        ]
        return min(times) if times else None

    async def _fire(self, project_id: int, slug: str, trigger: str = "schedule") -> None:
        try:
            self.runtime.start_run(project_id, slug, trigger=trigger)
        except Exception:
            log.exception("Scheduled %s of agent %s failed to start", trigger, slug)
