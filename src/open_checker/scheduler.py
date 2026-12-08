"""Cron scheduling of flows (in-process, APScheduler)."""

from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from .db import Database
from .models import Flow
from .runtime.runner import Runtime

log = logging.getLogger(__name__)


def validate_cron(expr: str) -> None:
    """Raise ValueError if ``expr`` is not a 5-field crontab expression."""
    CronTrigger.from_crontab(expr)


class FlowScheduler:
    def __init__(self, db: Database, runtime: Runtime, *, enabled: bool = True) -> None:
        self.db = db
        self.runtime = runtime
        self.enabled = enabled
        self._sched = AsyncIOScheduler(timezone="UTC")

    def start(self) -> None:
        if not self.enabled:
            return
        self._sched.start()
        with self.db.session() as s:
            for flow in s.scalars(select(Flow)):
                self._apply(flow)

    def shutdown(self) -> None:
        if self._sched.running:
            self._sched.shutdown(wait=False)

    def _job_id(self, flow_id: int) -> str:
        return f"flow-{flow_id}"

    def _apply(self, flow: Flow) -> None:
        job_id = self._job_id(flow.id)
        if flow.enabled and flow.schedule:
            try:
                self._sched.add_job(
                    self._fire,
                    CronTrigger.from_crontab(flow.schedule, timezone="UTC"),
                    id=job_id,
                    args=[flow.id],
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=3600,
                )
            except ValueError:
                log.warning("Invalid schedule for flow %s: %r", flow.id, flow.schedule)
        elif self._sched.get_job(job_id):
            self._sched.remove_job(job_id)

    def sync(self, flow: Flow) -> None:
        if self.enabled and self._sched.running:
            self._apply(flow)

    def remove(self, flow_id: int) -> None:
        if self.enabled and self._sched.running and self._sched.get_job(self._job_id(flow_id)):
            self._sched.remove_job(self._job_id(flow_id))

    def next_run(self, flow_id: int) -> datetime | None:
        if not (self.enabled and self._sched.running):
            return None
        job = self._sched.get_job(self._job_id(flow_id))
        return job.next_run_time if job else None

    async def _fire(self, flow_id: int) -> None:
        try:
            self.runtime.start_run(flow_id, kind="check", trigger="schedule")
        except Exception:
            log.exception("Scheduled run of flow %s failed to start", flow_id)
