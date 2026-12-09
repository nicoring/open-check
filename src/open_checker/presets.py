"""Starting points, not product logic: default playbooks and agent templates.

Everything here is written into a project's workspace as ordinary files, where the team (and,
with permission, the agents) can change it. Nothing in this module is consulted at run time.
"""

from __future__ import annotations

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
- **Playbook change** — a better way to do a recurring task. Replace the whole page, and keep what works.
- **Instructions change** — what an agent should focus on or how it should write. Only when the team
  asked for it or feedback shows a pattern.

Always give the reason: what you observed or what the human said.
""",
}


@dataclass
class Preset:
    key: str
    label: str
    description: str
    defaults: dict[str, Any] = field(default_factory=dict)
    instructions: str = ""


PRESETS: dict[str, Preset] = {
    p.key: p
    for p in [
        Preset(
            "blank",
            "Blank agent",
            "Start from scratch: you write the instructions.",
            {"tools": ["sources", "code", "knowledge"]},
            "Describe what this agent should do, for whom, and what a good result looks like.",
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
            },
            """\
Go through all customers and look for anything unusual or actionable across the sources: usage
changes, unhappy customers, errors that affect them, broken tracking, and opportunities.

Label each finding with one priority — `critical`, `high`, `medium` or `low` — and a category such as
`risk`, `incident`, `data-quality` or `opportunity`.""",
        ),
        Preset(
            "explore",
            "Explore & learn",
            "Explores the sources and proposes facts (baselines, profiles, how sources connect) for the "
            "other agents to use. Run it once at setup, then occasionally.",
            {"tools": ["sources", "code", "knowledge"], "skills": ["playbooks/learning-normal.md"]},
            """\
Explore every data source and learn what normal looks like. Propose what you learn as facts.
Your document summarizes what you learned and lists open questions for the team.""",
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
            """\
You help the team understand what the other agents report and what the data says. Answer with
evidence. When the team corrects you or the agents, propose the right change so it sticks.""",
        ),
        Preset(
            "triage",
            "Triage (chained)",
            "Runs after another agent and digs deeper into its most important findings.",
            {
                "tools": ["sources", "code", "knowledge", "dashboards"],
                "skills": ["playbooks/investigating.md"],
                "triggers": [{"type": "agent", "agent": "daily-customer-health", "when": "critical"}],
            },
            """\
You receive the critical findings of another agent. For each, investigate the likely cause and the
impact in more depth, and write a short brief for the person who has to act: what happened, why,
what is at stake, and the two or three concrete next steps.""",
        ),
        Preset(
            "reflection",
            "Reflection (self-improvement)",
            "Reviews recent runs, feedback and eval results, and proposes improvements to rules, "
            "playbooks and instructions.",
            {
                "tools": ["knowledge", "workspace"],
                "skills": ["playbooks/writing-knowledge.md"],
                "triggers": [{"type": "schedule", "cron": "0 6 * * 1"}],
            },
            """\
Review how the agents of this workspace have been doing: read recent runs, the team's feedback and
comments, and the latest evaluation results.

Look for patterns: the same correction made more than once, findings repeatedly rated not useful,
eval cases that fail, rules that expired or contradict each other, playbooks that are ignored.
Propose consolidated changes — one rule instead of three similar notes, a clearer playbook, a sharper
instruction — each with the evidence that motivates it. Prefer few, well-argued proposals.

Your document lists what you looked at, what you propose and why, and what you deliberately left alone.""",
        ),
    ]
}


def agent_file(preset: str, name: str, description: str = "", **overrides: Any) -> str:
    p = PRESETS[preset]
    data: dict[str, Any] = {
        "name": name,
        "description": description or p.description,
        "preset": preset,
        **p.defaults,
        **overrides,
    }
    data.setdefault("instructions", p.instructions)
    return AgentDef.model_validate(data).to_file()


def default_files() -> dict[str, str]:
    """Files every new project starts with: the default playbooks and an analyst for conversations."""
    return {
        **PLAYBOOKS,
        "agents/analyst.md": agent_file("analyst", "Analyst"),
    }
