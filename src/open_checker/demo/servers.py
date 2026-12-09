"""The demo data exposed as five separate MCP servers, one per fictional vendor system.

They run in-process, but go through exactly the same MCP client code path as a remote server,
so the demo exercises the real integration path.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from datetime import date
from typing import Any

from fastmcp import FastMCP

from .dataset import Dataset

DEMO_SOURCES: dict[str, str] = {
    "crm": "CRM: accounts, plans, ARR, seats, renewal dates, CSM owner.",
    "warehouse": "Data warehouse: daily active users and sessions per account.",
    "analytics": "Product analytics: event counts per event type and feature adoption.",
    "support": "Support desk & feedback: tickets (priority, sentiment) and NPS responses.",
    "observability": "Observability: per-service error rates and latency, deploys, error samples.",
}


def build_server(source: str, today: Callable[[], date] = date.today) -> FastMCP:
    if source not in DEMO_SOURCES:
        raise ValueError(f"Unknown demo source {source!r}")
    srv: FastMCP = FastMCP(f"demo-{source}", instructions=DEMO_SOURCES[source])

    def ds() -> Dataset:
        return Dataset(today=today())

    if source == "crm":

        @srv.tool
        def list_accounts() -> list[dict[str, Any]]:
            """List all customer accounts with plan, ARR, seats, renewal date and CSM."""
            return ds().list_accounts()

        @srv.tool
        def get_account(account_id: str) -> dict[str, Any]:
            """Get one account including key contacts."""
            return ds().get_account(account_id)

        @srv.tool
        def log_task(account_id: str, owner: str, title: str, due: str | None = None) -> dict[str, Any]:
            """Create a follow-up task for an account in the CRM (assigned to ``owner``). Writes data."""
            ds().get_account(account_id)  # unknown accounts are an error
            return {
                "task_id": f"T-{zlib.crc32(f'{account_id}/{title}'.encode()) % 100000:05d}",
                "account_id": account_id,
                "owner": owner,
                "title": title,
                "due": due,
                "status": "created",
            }

    elif source == "warehouse":

        @srv.tool
        def daily_usage(account_id: str | None = None, days: int = 14) -> list[dict[str, Any]]:
            """Daily active users and sessions. Omit account_id to get all accounts."""
            return ds().daily_usage(account_id, days)

    elif source == "analytics":

        @srv.tool
        def event_counts(account_id: str, days: int = 14) -> list[dict[str, Any]]:
            """Daily counts per tracked event type for one account."""
            return ds().event_counts(account_id, days)

        @srv.tool
        def feature_adoption(account_id: str) -> dict[str, Any]:
            """Share of active users using each feature, with 30-day trend."""
            return ds().feature_adoption(account_id)

    elif source == "support":

        @srv.tool
        def list_tickets(account_id: str | None = None, days: int = 14) -> list[dict[str, Any]]:
            """Support tickets (newest first) with priority, sentiment (-1..1) and status."""
            return ds().list_tickets(account_id, days)

        @srv.tool
        def nps_responses(days: int = 30) -> list[dict[str, Any]]:
            """Latest NPS survey responses per account."""
            return ds().nps_responses(days)

    else:

        @srv.tool
        def service_health(account_id: str | None = None, days: int = 7) -> list[dict[str, Any]]:
            """Daily error rate and p95 latency per service and account."""
            return ds().service_health(account_id, days)

        @srv.tool
        def recent_deploys(days: int = 7) -> list[dict[str, Any]]:
            """Deploys in the last N days."""
            return ds().recent_deploys(days)

        @srv.tool
        def error_samples(
            account_id: str, service: str | None = None, limit: int = 5
        ) -> list[dict[str, Any]]:
            """Top error messages for an account (optionally one service)."""
            return ds().error_samples(account_id, service, limit)

    return srv
