"""Deterministic synthetic data for a fictional B2B SaaS company.

Planted situations (the things a good daily check should find by *combining* sources):

* ``copperleaf`` — usage down ~35% over the last days + angry tickets about exports + renewal
  in 24 days → churn risk.
* ``dunmore`` — error rate on the checkout-sync service jumped after release 2.14 two days ago
  → incident affecting a customer.
* ``granite`` — 48/50 seats used, advanced-reports adoption climbing, asking about SSO
  → expansion opportunity.
* ``everfield`` — ``report_viewed`` events dropped to zero while active users are flat
  → tracking / data-quality problem, not a real usage drop.
* ``brightline`` and ``fablewood`` — healthy.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

ACCOUNTS: list[dict[str, Any]] = [
    {
        "id": "brightline",
        "name": "Brightline Logistics",
        "plan": "Business",
        "arr": 84_000,
        "seats": 120,
        "seats_used": 97,
        "renewal_in_days": 180,
        "csm": "Maya",
        "segment": "Mid-market",
    },
    {
        "id": "copperleaf",
        "name": "Copperleaf Health",
        "plan": "Enterprise",
        "arr": 312_000,
        "seats": 400,
        "seats_used": 341,
        "renewal_in_days": 24,
        "csm": "Jonas",
        "segment": "Enterprise",
    },
    {
        "id": "dunmore",
        "name": "Dunmore Retail",
        "plan": "Enterprise",
        "arr": 198_000,
        "seats": 250,
        "seats_used": 233,
        "renewal_in_days": 210,
        "csm": "Maya",
        "segment": "Enterprise",
    },
    {
        "id": "everfield",
        "name": "Everfield Bank",
        "plan": "Enterprise",
        "arr": 260_000,
        "seats": 300,
        "seats_used": 276,
        "renewal_in_days": 95,
        "csm": "Priya",
        "segment": "Enterprise",
    },
    {
        "id": "fablewood",
        "name": "Fablewood Media",
        "plan": "Starter",
        "arr": 18_000,
        "seats": 25,
        "seats_used": 19,
        "renewal_in_days": 300,
        "csm": "Priya",
        "segment": "SMB",
    },
    {
        "id": "granite",
        "name": "Granite Labs",
        "plan": "Business",
        "arr": 42_000,
        "seats": 50,
        "seats_used": 48,
        "renewal_in_days": 130,
        "csm": "Jonas",
        "segment": "Mid-market",
    },
]

_BASE_USERS = {
    "brightline": 80,
    "copperleaf": 290,
    "dunmore": 205,
    "everfield": 240,
    "fablewood": 15,
    "granite": 36,
}
EVENT_TYPES = ["dashboard_viewed", "report_viewed", "export_created", "alert_configured"]
SERVICES = ["api-gateway", "checkout-sync", "reporting"]


@dataclass(frozen=True)
class Dataset:
    today: date

    def days(self, n: int) -> list[date]:
        n = max(1, min(n, 60))
        return [self.today - timedelta(days=i) for i in range(n - 1, -1, -1)]

    def _rng(self, *key: object) -> random.Random:
        return random.Random("|".join(str(k) for k in key))

    def _account(self, account_id: str) -> dict[str, Any]:
        for a in ACCOUNTS:
            if a["id"] == account_id:
                return a
        raise ValueError(f"Unknown account_id {account_id!r}. Use list_accounts() to see valid ids.")

    # ------------------------------------------------------------------ CRM

    def list_accounts(self) -> list[dict[str, Any]]:
        out = []
        for a in ACCOUNTS:
            row = {k: v for k, v in a.items() if k != "renewal_in_days"}
            row["renewal_date"] = (self.today + timedelta(days=a["renewal_in_days"])).isoformat()
            out.append(row)
        return out

    def get_account(self, account_id: str) -> dict[str, Any]:
        a = self._account(account_id)
        row = {k: v for k, v in a.items() if k != "renewal_in_days"}
        row["renewal_date"] = (self.today + timedelta(days=a["renewal_in_days"])).isoformat()
        row["contacts"] = [
            {"name": f"{a['name'].split()[0]} Admin", "role": "Admin"},
            {"name": f"{a['name'].split()[0]} Champion", "role": "Champion"},
        ]
        return row

    # ------------------------------------------------------------------ warehouse

    def _active_users(self, account_id: str, d: date) -> int:
        base = _BASE_USERS[account_id]
        age = (self.today - d).days
        rng = self._rng("au", account_id, d.isoformat())
        weekend = d.weekday() >= 5
        v = base * (0.55 if weekend else 1.0) * rng.uniform(0.94, 1.06)
        if account_id == "copperleaf" and age <= 5:
            v *= 0.62 + 0.03 * age  # steady decline into today
        if account_id == "granite":
            v *= 1 + (30 - min(age, 30)) * 0.006  # slow growth
        return max(0, round(v))

    def daily_usage(self, account_id: str | None = None, days: int = 14) -> list[dict[str, Any]]:
        ids = [account_id] if account_id else [a["id"] for a in ACCOUNTS]
        for i in ids:
            self._account(i)
        rows = []
        for i in ids:
            for d in self.days(days):
                au = self._active_users(i, d)
                rng = self._rng("sess", i, d.isoformat())
                rows.append(
                    {
                        "account_id": i,
                        "date": d.isoformat(),
                        "active_users": au,
                        "sessions": round(au * rng.uniform(1.6, 2.1)),
                    }
                )
        return rows

    # ------------------------------------------------------------------ product analytics

    def event_counts(self, account_id: str, days: int = 14) -> list[dict[str, Any]]:
        self._account(account_id)
        rows = []
        for d in self.days(days):
            au = self._active_users(account_id, d)
            age = (self.today - d).days
            for ev in EVENT_TYPES:
                rng = self._rng("ev", account_id, ev, d.isoformat())
                per_user = {
                    "dashboard_viewed": 6,
                    "report_viewed": 3,
                    "export_created": 0.6,
                    "alert_configured": 0.05,
                }[ev]
                v = au * per_user * rng.uniform(0.85, 1.15)
                if account_id == "everfield" and ev == "report_viewed" and age <= 1:
                    v = 0  # tracking broke
                if account_id == "copperleaf" and ev == "export_created" and age <= 5:
                    v *= 0.25  # exports are failing
                rows.append({"date": d.isoformat(), "event": ev, "count": round(v)})
        return rows

    def feature_adoption(self, account_id: str) -> dict[str, Any]:
        a = self._account(account_id)
        rng = self._rng("fa", account_id)
        adoption = {
            "dashboards": round(rng.uniform(0.7, 0.95), 2),
            "scheduled_reports": round(rng.uniform(0.2, 0.5), 2),
            "advanced_reports": round(rng.uniform(0.05, 0.2), 2),
            "alerts": round(rng.uniform(0.1, 0.3), 2),
        }
        trend = dict.fromkeys(adoption, "flat")
        if account_id == "granite":
            adoption["advanced_reports"] = 0.58
            trend["advanced_reports"] = "up sharply (+31pts in 30d)"
        if account_id == "copperleaf":
            trend["scheduled_reports"] = "down (-12pts in 7d)"
        return {"account_id": account_id, "plan": a["plan"], "adoption": adoption, "trend_30d": trend}

    # ------------------------------------------------------------------ support / feedback

    def list_tickets(self, account_id: str | None = None, days: int = 14) -> list[dict[str, Any]]:
        tickets: list[dict[str, Any]] = []
        n = 0

        def add(acc: str, age: int, subject: str, priority: str, sentiment: float, status: str) -> None:
            nonlocal n
            if age >= days:
                return
            n += 1
            tickets.append(
                {
                    "id": f"T-{1040 + n}",
                    "account_id": acc,
                    "created": (self.today - timedelta(days=age)).isoformat(),
                    "subject": subject,
                    "priority": priority,
                    "sentiment": sentiment,
                    "status": status,
                }
            )

        add("brightline", 9, "How to share a dashboard with a contractor?", "low", 0.4, "solved")
        add("fablewood", 6, "Invoice address change", "low", 0.2, "solved")
        add("everfield", 12, "Question about data retention policy", "normal", 0.1, "solved")
        add("copperleaf", 4, "CSV export times out for large reports", "high", -0.6, "open")
        add(
            "copperleaf",
            3,
            "Exports still failing - blocking our monthly board pack",
            "urgent",
            -0.85,
            "open",
        )
        add("copperleaf", 2, "Dashboards very slow since last week", "high", -0.7, "open")
        add("copperleaf", 1, "Considering alternatives if export is not fixed", "urgent", -0.9, "open")
        add("dunmore", 1, "Orders not syncing to the warehouse system", "urgent", -0.7, "open")
        add("dunmore", 0, "Checkout sync errors (500) since Tuesday", "high", -0.6, "open")
        add("granite", 8, "Do you support SSO / SAML on the Business plan?", "normal", 0.3, "open")
        add("granite", 3, "Need 10 more seats for the analytics team", "normal", 0.5, "open")
        if account_id:
            tickets = [t for t in tickets if t["account_id"] == account_id]
        return sorted(tickets, key=lambda t: t["created"], reverse=True)

    def nps_responses(self, days: int = 30) -> list[dict[str, Any]]:
        out = []
        for a in ACCOUNTS:
            rng = self._rng("nps", a["id"])
            score = rng.randint(7, 10)
            comment = "Works well for us."
            if a["id"] == "copperleaf":
                score, comment = 3, "Reliability of exports has gotten worse."
            if a["id"] == "granite":
                score, comment = 10, "Love the advanced reports, we want it for the whole company."
            out.append(
                {
                    "account_id": a["id"],
                    "date": (self.today - timedelta(days=rng.randint(2, max(3, days - 1)))).isoformat(),
                    "score": score,
                    "comment": comment,
                }
            )
        return out

    # ------------------------------------------------------------------ observability

    def service_health(self, account_id: str | None = None, days: int = 7) -> list[dict[str, Any]]:
        ids = [account_id] if account_id else [a["id"] for a in ACCOUNTS]
        rows = []
        for i in ids:
            self._account(i)
            for d in self.days(days):
                age = (self.today - d).days
                for svc in SERVICES:
                    rng = self._rng("sh", i, svc, d.isoformat())
                    err = rng.uniform(0.002, 0.006)
                    p95 = rng.uniform(180, 260)
                    if i == "dunmore" and svc == "checkout-sync" and age <= 2:
                        err = 0.061 + 0.01 * (2 - age)
                        p95 = 900 + 150 * (2 - age)
                    if i == "copperleaf" and svc == "reporting" and age <= 6:
                        p95 = 1400 + 200 * (6 - age)
                        err = 0.018
                    rows.append(
                        {
                            "account_id": i,
                            "date": d.isoformat(),
                            "service": svc,
                            "error_rate": round(err, 4),
                            "p95_ms": round(p95),
                            "requests": round(_BASE_USERS[i] * 40 * rng.uniform(0.9, 1.1)),
                        }
                    )
        return rows

    def recent_deploys(self, days: int = 7) -> list[dict[str, Any]]:
        deploys: list[dict[str, Any]] = [
            {"service": "reporting", "version": "5.3.0", "age": 6, "note": "New export pipeline"},
            {"service": "api-gateway", "version": "3.9.1", "age": 4, "note": "Dependency bumps"},
            {"service": "checkout-sync", "version": "2.14.0", "age": 2, "note": "Batching for order sync"},
        ]
        return [
            {
                "service": d["service"],
                "version": d["version"],
                "deployed_at": (self.today - timedelta(days=int(d["age"]))).isoformat(),
                "note": d["note"],
            }
            for d in deploys
            if int(d["age"]) < days
        ]

    def error_samples(
        self, account_id: str, service: str | None = None, limit: int = 5
    ) -> list[dict[str, Any]]:
        self._account(account_id)
        samples: list[dict[str, Any]] = []
        if account_id == "dunmore":
            samples += [
                {
                    "service": "checkout-sync",
                    "message": "BatchTooLarge: order batch exceeds 500 items (got 742)",
                    "count": 1830,
                    "first_seen": (self.today - timedelta(days=2)).isoformat(),
                },
                {
                    "service": "checkout-sync",
                    "message": "Upstream 500 from warehouse-connector",
                    "count": 214,
                    "first_seen": (self.today - timedelta(days=2)).isoformat(),
                },
            ]
        if account_id == "copperleaf":
            samples.append(
                {
                    "service": "reporting",
                    "message": "ExportTimeout: export job exceeded 120s (rows=1.2M)",
                    "count": 96,
                    "first_seen": (self.today - timedelta(days=5)).isoformat(),
                }
            )
        if service:
            samples = [s for s in samples if s["service"] == service]
        return samples[:limit]
