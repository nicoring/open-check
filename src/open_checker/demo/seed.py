"""Create a ready-to-explore demo project."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..knowledge.wiki import Wiki
from ..models import Connector, Flow, Project
from .servers import DEMO_SOURCES

DEMO_SLUG = "acme-saas"

_OVERVIEW = """\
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


def seed_demo(session: Session, wiki_root: object) -> Project:
    """Create (or return) the demo project with its five sources and two flows."""
    from pathlib import Path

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
                project_id=project.id, name=source, kind="demo", description=desc, config={"source": source}
            )
        )
    session.add_all(
        [
            Flow(
                project_id=project.id,
                name="Daily customer health",
                description="Morning check across all customers for the CS and product leads.",
                instructions=(
                    "Go through every customer and check usage, support tickets and feedback, service "
                    "health and commercial context (renewals, seats). Flag churn risks, customer-facing "
                    "incidents, data-quality problems and expansion opportunities. Combine signals across "
                    "sources: a usage drop matters more when there are unhappy tickets and a renewal is "
                    "near; an error spike matters more when it hits a customer's workflow."
                ),
                audience="VP Customer Success and Head of Product",
                schedule="0 7 * * 1-5",
            ),
            Flow(
                project_id=project.id,
                name="Reliability by customer",
                description="Which customers are affected by errors and latency right now, and why.",
                instructions=(
                    "Look at service health per customer, recent deploys and error samples. Correlate "
                    "regressions with deploys and with support tickets. Only report what affects customers."
                ),
                audience="Engineering manager on call",
                connector_ids=[],
                schedule=None,
            ),
        ]
    )
    session.flush()
    wiki = Wiki(Path(str(wiki_root)), project)
    if wiki.read("overview.md") is None:
        wiki.write(session, "overview.md", _OVERVIEW, author="user", reason="Initial setup")
    return project
