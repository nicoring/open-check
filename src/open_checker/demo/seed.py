"""Create a ready-to-explore demo project: sources, agents, a dashboard and test cases, all as files."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..knowledge.store import Store
from ..models import Connector, Project
from ..presets import agent_file, default_files
from .servers import DEMO_SOURCES

DEMO_SLUG = "acme-saas"

OVERVIEW = """\
# Company overview

We sell a B2B analytics product (dashboards, scheduled reports, exports, alerts) to mid-market
and enterprise customers. Revenue is ARR-based with annual renewals.

## What matters most
- **Renewals**: an enterprise account losing engagement in the 60 days before renewal is our
  biggest risk.
- **Customer-facing incidents**: errors that hit a specific customer's workflow (order sync,
  exports) escalate fast.
- **Expansion**: accounts near their seat limit or adopting advanced features are upsell
  candidates.

## Teams
- Customer success: Maya, Jonas, Priya (see the CSM field in the CRM).
- Engineering on-call owns `api-gateway`, `checkout-sync` and `reporting`.
"""

CUSTOMER_DASHBOARD = """\
title: Customer health
description: Everything about one customer on one page. Pick the customer at the top.
variables:
  - name: customer
    label: Customer
    query: {source: crm, tool: list_accounts}
    value_field: id
    text_field: name
panels:
  - title: Account
    viz: table
    width: full
    query: {source: crm, tool: get_account, args: {account_id: "${customer}"}}
  - title: Daily active users (30 days)
    viz: timeseries
    query: {source: warehouse, tool: daily_usage, args: {account_id: "${customer}", days: 30}}
    options: {fields: [date, active_users], unit: users}
  - title: Product events by type
    viz: timeseries
    query: {source: analytics, tool: event_counts, args: {account_id: "${customer}", days: 30}}
    options: {series_by: event}
  - title: Feature adoption
    viz: bar
    query:
      code: |
        import analytics
        r = await analytics.feature_adoption(account_id=customer)
        [{"feature": k.replace("_", " "), "adoption": round(v * 100)} for k, v in r["adoption"].items()]
    options: {unit: "%"}
  - title: Error rate by service
    viz: timeseries
    query: {source: observability, tool: service_health, args: {account_id: "${customer}", days: 14}}
    options: {series_by: service, fields: [date, error_rate], unit: "%", scale: 100, decimals: 1}
  - title: Support tickets (14 days)
    viz: table
    width: full
    query: {source: support, tool: list_tickets, args: {account_id: "${customer}"}}
    options: {fields: [id, created, priority, subject, status]}
"""

PORTFOLIO_DASHBOARD = """\
title: Portfolio
description: All customers at a glance.
panels:
  - title: Customers
    viz: stat
    width: third
    query:
      code: |
        import crm
        accounts = await crm.list_accounts()
        {"customers": len(accounts), "total ARR": sum(a["arr"] for a in accounts)}
  - title: ARR by customer
    viz: bar
    width: half
    query: {source: crm, tool: list_accounts}
    options: {fields: [name, arr], unit: "$"}
  - title: Seat usage
    viz: table
    width: full
    query: {source: crm, tool: list_accounts}
    options: {fields: [name, plan, seats_used, seats, renewal_date, csm]}
"""

CASES = {
    "evals/customer-success/finds-planted-situations.yaml": """\
title: Finds the situations that need attention
description: The four real issues in the demo data, each only visible when sources are combined.
expect:
  - finding: copperleaf
  - finding: dunmore
  - finding: everfield
  - finding: granite
  - mentions: "2.14.0"
""",
    "evals/customer-success/quiet-on-healthy-customers.yaml": """\
title: Stays quiet about healthy customers
expect:
  - no_finding: brightline
  - no_finding: fablewood
""",
    "evals/customer-success/actionable.yaml": """\
title: Recommendations are actionable
expect:
  - judge: Every finding names who should act (a person or a team) and what they should do.
""",
}


def seed_demo(session: Session, workspace_root: Path) -> Project:
    """Create (or return) the demo project."""
    existing = session.scalars(select(Project).where(Project.slug == DEMO_SLUG)).first()
    if existing is not None:
        return existing
    project = Project(
        slug=DEMO_SLUG,
        name="Acme SaaS",
        description="Fictional B2B analytics company with six customers, used to demo open-checker.",
    )
    session.add(project)
    session.flush()
    for source, desc in DEMO_SOURCES.items():
        session.add(
            Connector(
                project_id=project.id,
                name=source,
                kind="demo",
                description=desc,
                config={"source": source},
                # writing to the CRM needs a human's OK: the run pauses until someone decides
                tool_policy={"log_task": "ask"} if source == "crm" else {},
            )
        )
    session.flush()
    files = {
        **default_files(),
        "overview.md": OVERVIEW,
        "agents/customer-success.md": agent_file(
            "csm",
            "Customer success manager",
            "Daily check across all customers for the customer success team (Maya, Jonas, Priya).",
        ),
        "agents/reliability.md": agent_file(
            "check",
            "Reliability by customer",
            "Which customers are affected by errors and latency right now, and why. For the engineer on call.",
            sources=["observability", "support", "crm"],
            triggers=[{"type": "webhook"}],
            goal=(
                "No customer suffers from errors or slowness without on-call knowing which customers are hit, "
                "since when, and the likely cause. Only what affects customers matters."
            ),
            approach=(
                "1. Check service health per customer for the last days.\n"
                "2. Correlate regressions with recent deploys and with support tickets.\n"
                "3. Report each customer-facing problem as a finding labelled `critical`, `high`, `medium` "
                "or `low`, with the probable cause and who should act."
            ),
        ),
        "agents/explore.md": agent_file("explore", "Explore & learn"),
        "agents/triage.md": agent_file("triage", "Critical triage"),
        "dashboards/customer-health.yaml": CUSTOMER_DASHBOARD,
        "dashboards/portfolio.yaml": PORTFOLIO_DASHBOARD,
        **CASES,
    }
    store = Store(workspace_root, project)
    for path, content in files.items():
        if store.read(path) is None:
            store.write(session, path, content, author="system", reason="Demo setup")
    return project
