"""Starting points, not product logic: default playbooks and agent templates.

Everything here is written into a project's workspace as ordinary files, where the team (and,
with permission, the agents) can change it. Nothing in this module is consulted at run time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .knowledge.defs import AgentDef

PLAYBOOKS: dict[str, str] = {
    "playbooks/briefing-style.md": """\
# Briefing style

How to write a recurring check for a busy reader (someone with two minutes).

- Start with one sentence that says what matters most today, or that all is well.
- Then the few things that need attention, most important first. For each: what is going on, the
  evidence (numbers and where they come from), why it matters, and the recommended next step with an
  owner. Combine signals from several sources into one item rather than listing fragments.
- Be honest about confidence. Say when data is missing or a source was unavailable.
- Add a panel only when it helps the reader see the point faster: the metric that moved (with the
  change highlighted), the affected customers, a status overview. Usually one to three.
- End with a short line on what you checked and found fine, so silence is not ambiguous.
- No filler, no restating the instructions, no generic advice.
""",
    "playbooks/investigating.md": """\
# Investigating an anomaly

When something looks odd, before reporting it:

1. **Compare with normal.** Use the baselines in the facts; otherwise compare with the same weekdays of
   previous weeks (weekends are usually lower).
2. **Rule out measurement problems.** A metric that drops to zero while related metrics are flat is more
   likely broken tracking than a real change.
3. **Look for a cause in other sources.** Deploys and incidents in observability, support tickets,
   product changes, contract events (renewals, downgrades) in the CRM.
4. **Quantify the impact.** Who is affected, how much, since when, and what is at stake (ARR, renewal
   date, number of users).
5. **Check what the team already knows.** Facts and rules may say it is expected or already handled.
""",
    "playbooks/learning-normal.md": """\
# Learning what normal looks like

Exploration runs build the knowledge later runs rely on. Go through every source and write down:

- **Baselines**: typical values and ranges of the key metrics, per entity where they differ, and weekly
  patterns.
- **Profiles**: for each important entity (customer, service, feature), the context a colleague would
  need: plan, size, owner, renewal dates, what they use, known issues.
- **How sources connect**: the join keys, units, time zones and quirks (late data, sampling, gaps).

Propose each as a separate fact page (`baselines.md`, `customers/<id>.md`, `data-sources.md`).
Facts are durable and factual: no one-off observations, no opinions.
""",
    "playbooks/writing-knowledge.md": """\
# Writing knowledge

Use `propose_change` so the next run is better than this one.

- **Fact** — something true about the world that will stay true for a while ("Copperleaf renews on
  2027-01-01; CSM is Jonas"). Append short, dated notes to the right page.
- **Rule** — a binding instruction from the team, ideally one line, with an expiry date when it is
  temporary ("Don't flag Everfield's report_viewed gap until 2027-01-15: SDK migration").
- **Approach change** — a better way for an agent to reach its goal (`update_approach`): which steps,
  sources, thresholds and exceptions. Rewrite the whole list and keep what works.
- **Playbook change** — a better way to do a task several agents share. Replace the whole page.
- **Goal** — what the team cares about. Never changed by an agent; if it seems wrong, say so.

Always give the reason: what you observed or what the human said.
""",
}


@dataclass
class Preset:
    key: str
    label: str
    description: str
    defaults: dict[str, Any] = field(default_factory=dict)
    goal: str = ""
    approach: str = ""


LEARNS = {
    "policy": {"approach": "auto_if_evals"},
    "learning": {"reflect": "0 5 * * 1"},
}
"""Task agents improve their approach weekly; changes apply when their test cases still pass."""

PRESETS: dict[str, Preset] = {
    p.key: p
    for p in [
        Preset(
            "blank",
            "Blank agent",
            "Start from scratch: you write the goal, the agent learns the approach with you.",
            {"tools": ["sources", "code", "knowledge"]},
            """What outcome do you care about, for whom, and how do you know it's going well? Be specific about
what matters to you and what doesn't.""",
            """1. Describe the first thing you would check, and where (which source or dashboard).
2. Then the next one. The agent improves these steps from your feedback.""",
        ),
        Preset(
            "csm",
            "Customer success manager",
            "Keeps your customers healthy and growing: spots churn risks and expansion early and makes "
            "sure someone acts on them.",
            {
                "tools": ["sources", "code", "knowledge", "dashboards"],
                "skills": ["playbooks/briefing-style.md", "playbooks/investigating.md"],
                "output": {"findings": True},
                "triggers": [{"type": "schedule", "cron": "0 7 * * 1-5"}],
                **LEARNS,
            },
            """No customer churns or shrinks without us seeing it coming, and no expansion opportunity goes
unnoticed.

What I care about, in this order:
- **Renewals at risk**: any customer whose renewal is within 90 days and whose engagement or
  sentiment is slipping.
- **Customer-facing problems**: errors or incidents that hit a customer's workflow, before they
  escalate.
- **Expansion**: customers close to their seat limit or adopting advanced features.

What I don't need: noise about healthy customers, or internal issues no customer notices.

Good looks like: every item names the customer, the evidence, what's at stake (ARR, renewal date)
and who should do what by when.""",
            """1. List all customers with their ARR, renewal date and owner (CSM).
2. For each, compare recent usage with the same weekdays of earlier weeks; note drops over 20%.
3. Check open support tickets and NPS: unhappy or urgent tickets raise the risk.
4. Check service health per customer and recent deploys for errors that hit them.
5. Combine the signals per customer: a usage drop matters more with unhappy tickets and a near
   renewal. Rule out broken tracking before calling it a usage problem.
6. Report each risk or opportunity as a finding with a priority (`critical`, `high`, `medium`,
   `low`) and a category (`risk`, `incident`, `data-quality`, `opportunity`).
7. For each critical renewal risk, create a follow-up task for the customer's CSM in the CRM.""",
        ),
        Preset(
            "check",
            "Recurring check",
            "Goes through your sources (or dashboards) on a schedule and reports what needs attention, "
            "with findings tracked across runs.",
            {
                "tools": ["sources", "code", "knowledge", "dashboards"],
                "skills": ["playbooks/briefing-style.md", "playbooks/investigating.md"],
                "output": {"findings": True},
                "triggers": [{"type": "schedule", "cron": "0 7 * * 1-5"}],
                **LEARNS,
            },
            """Nothing that needs attention goes unnoticed: unusual or actionable changes across our sources are
reported early, with evidence, and nothing else.""",
            """1. Go through every source and every customer.
2. Look for usage changes, unhappy customers, errors that affect them, broken tracking and
   opportunities. Compare with normal (baselines in the facts, or earlier weeks).
3. Report each as a finding labelled with one priority (`critical`, `high`, `medium`, `low`) and a
   category (`risk`, `incident`, `data-quality`, `opportunity`).""",
        ),
        Preset(
            "explore",
            "Explore & learn",
            "Explores the sources and proposes facts (baselines, profiles, how sources connect) for the "
            "other agents to use. Run it once at setup, then occasionally.",
            {"tools": ["sources", "code", "knowledge"], "skills": ["playbooks/learning-normal.md"]},
            """The other agents know what normal looks like: baselines, customer profiles and how the sources
connect are written down as facts.""",
            """1. Explore every data source and what its tools return.
2. Work out baselines, profiles and how the sources connect.
3. Propose each as a fact. Summarize what you learned and list open questions for the team.""",
        ),
        Preset(
            "analyst",
            "Analyst (conversations)",
            "Answers questions and drill-downs about anything in the workspace, and turns corrections "
            "into knowledge.",
            {
                "tools": ["sources", "code", "knowledge", "dashboards", "workspace"],
                "skills": ["playbooks/investigating.md", "playbooks/writing-knowledge.md"],
            },
            """The team understands what the agents report and what the data says, and their corrections stick.""",
            """1. Answer with evidence from the sources, citing numbers.
2. When the team corrects you or the agents, propose the change that makes it stick (a fact, a
   rule, or an improvement to an agent's approach).""",
        ),
        Preset(
            "triage",
            "Triage (chained)",
            "Runs after another agent and digs deeper into its most important findings.",
            {
                "tools": ["sources", "code", "knowledge", "dashboards"],
                "skills": ["playbooks/investigating.md"],
                "triggers": [{"type": "agent", "agent": "customer-success", "when": "critical"}],
            },
            """Whoever has to act on a critical finding gets a brief they can act on right away.""",
            """1. For each critical finding you receive, investigate the likely cause and the impact in depth.
2. Write a short brief: what happened, why, what is at stake, and two or three concrete next
   steps with owners.""",
        ),
    ]
}


_BLOCK_START = re.compile(r"^(\s*$|[-*] |\d+\. |#)")


def unwrap(text: str) -> str:
    """Join hard-wrapped lines, so each paragraph, bullet and step is one line (nicer to edit and diff)."""
    out: list[str] = []
    for line in text.splitlines():
        if out and out[-1].strip() and not _BLOCK_START.match(line):
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
    return "\n".join(out)


def agent_file(preset: str, name: str, description: str = "", **overrides: Any) -> str:
    p = PRESETS[preset]
    data: dict[str, Any] = {
        "name": name,
        "description": description or p.description,
        "preset": preset,
        **p.defaults,
        **overrides,
    }
    data.setdefault("goal", unwrap(p.goal))
    data.setdefault("approach", unwrap(p.approach))
    return AgentDef.model_validate(data).to_file()


def default_files() -> dict[str, str]:
    """Files every new project starts with: the default playbooks and an analyst for conversations."""
    return {
        **PLAYBOOKS,
        "agents/analyst.md": agent_file("analyst", "Analyst"),
    }
