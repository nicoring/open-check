"""Offline "demo" model: a deterministic stand-in for an LLM.

It lets the whole product be used without an API key, while exercising the real runtime path:
it writes analysis code that runs in the Monty sandbox against the (MCP) demo sources, reads the
facts, rules and feedback from its instructions, proposes knowledge through the real tools, and
returns the agent output (a document with panels, plus findings).

It only understands the demo dataset. With other sources it reports that a real model is needed.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from .report import (
    EntityGridBlock,
    EntityStatus,
    Evidence,
    Health,
    Insight,
    InsightKind,
    KpiBlock,
    KpiItem,
    LearningProposal,
    Point,
    Report,
    Series,
    Severity,
    TableBlock,
    TimeseriesBlock,
    to_output,
)

DEMO_MODULES = ("crm", "warehouse", "analytics", "support", "observability")

CHECK_SCRIPT = """\
import asyncio
import crm, warehouse, analytics, support, observability

accounts = await crm.list_accounts()
ids = [a['id'] for a in accounts]
usage, tickets, health, deploys, nps = await asyncio.gather(
    warehouse.daily_usage(days=21),
    support.list_tickets(days=14),
    observability.service_health(days=7),
    observability.recent_deploys(days=7),
    support.nps_responses(days=30),
)
events = await asyncio.gather(*[analytics.event_counts(account_id=i, days=14) for i in ids])
adoption = await asyncio.gather(*[analytics.feature_adoption(account_id=i) for i in ids])

def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else 0

signals = {}
for idx, acc in enumerate(accounts):
    i = acc['id']
    series = [r for r in usage if r['account_id'] == i]
    vals = [r['active_users'] for r in series]
    recent = vals[-3:]
    base = [mean([vals[j - 7], vals[j - 14]]) for j in range(len(vals) - 3, len(vals))]
    t = [x for x in tickets if x['account_id'] == i]
    open_t = [x for x in t if x['status'] == 'open']
    services = {}
    h = [x for x in health if x['account_id'] == i]
    for svc in sorted(set([x['service'] for x in h])):
        rows = [x for x in h if x['service'] == svc]
        services[svc] = {
            'err_recent': max([x['error_rate'] for x in rows[-2:]]),
            'err_before': round(mean([x['error_rate'] for x in rows[:-2]]), 4),
            'p95_recent': max([x['p95_ms'] for x in rows[-2:]]),
            'p95_before': round(mean([x['p95_ms'] for x in rows[:-3]])),
        }
    ev = events[idx]
    drops = []
    for name in sorted(set([e['event'] for e in ev])):
        rows = [e for e in ev if e['event'] == name]
        prior = mean([e['count'] for e in rows[:-1]])
        if prior > 20 and rows[-1]['count'] < prior * 0.3:
            drops.append({'event': name, 'last': rows[-1]['count'], 'prior_avg': round(prior)})
    score = [n['score'] for n in nps if n['account_id'] == i]
    signals[i] = {
        'usage_recent': round(mean(recent), 1),
        'usage_baseline': round(mean(base), 1),
        'usage_series': [[r['date'], r['active_users']] for r in series],
        'open_tickets': [[x['id'], x['priority'], x['sentiment'], x['subject'], x['created']] for x in open_t],
        'services': services,
        'event_drops': drops,
        'adoption': adoption[idx],
        'nps': score[0] if score else None,
        'nps_comment': [n['comment'] for n in nps if n['account_id'] == i][0],
    }
{'accounts': accounts, 'signals': signals, 'deploys': deploys}
"""

TRAINING_SCRIPT = """\
import asyncio
import crm, warehouse, analytics, support, observability

accounts = await crm.list_accounts()
ids = [a['id'] for a in accounts]
usage, health, tickets = await asyncio.gather(
    warehouse.daily_usage(days=28),
    observability.service_health(days=14),
    support.list_tickets(days=30),
)
events = await asyncio.gather(*[analytics.event_counts(account_id=i, days=21) for i in ids])

def mean(xs):
    return sum(xs) / len(xs) if xs else 0

out = {}
for idx, acc in enumerate(accounts):
    i = acc['id']
    # baseline window: 7..27 days ago, to keep current anomalies out of "normal"
    rows = [r for r in usage if r['account_id'] == i][:-7]
    au = [r['active_users'] for r in rows]
    top = sorted(au)[len(au) // 2:]
    low = sorted(au)[:len(au) // 3]
    h = [x for x in health if x['account_id'] == i][: -3 * 3]
    svc = {}
    for s in sorted(set([x['service'] for x in h])):
        r = [x for x in h if x['service'] == s]
        svc[s] = {'err': round(mean([x['error_rate'] for x in r]), 4), 'p95': round(mean([x['p95_ms'] for x in r]))}
    ev = events[idx][: -7 * 4]
    per_event = {}
    for name in sorted(set([e['event'] for e in ev])):
        per_event[name] = round(mean([e['count'] for e in ev if e['event'] == name]))
    out[i] = {
        'weekday_active_users': round(mean(top)),
        'weekend_active_users': round(mean(low)),
        'services': svc,
        'events_per_day': per_event,
        'tickets_30d': len([t for t in tickets if t['account_id'] == i]),
    }
{'accounts': accounts, 'baselines': out}
"""


def _account_script(account_id: str) -> str:
    return f"""\
import asyncio
import crm, warehouse, support, observability, analytics
acc, usage, tickets, health, errors, adoption = await asyncio.gather(
    crm.get_account(account_id={account_id!r}),
    warehouse.daily_usage(account_id={account_id!r}, days=14),
    support.list_tickets(account_id={account_id!r}, days=14),
    observability.service_health(account_id={account_id!r}, days=3),
    observability.error_samples(account_id={account_id!r}),
    analytics.feature_adoption(account_id={account_id!r}),
)
worst = sorted(health, key=lambda r: r['error_rate'], reverse=True)[:3]
{{'account': acc, 'usage': [[u['date'], u['active_users']] for u in usage], 'tickets': tickets,
  'worst_service_days': worst, 'errors': errors, 'adoption': adoption}}
"""


# --------------------------------------------------------------------------- helpers


def _last_request(messages: list[ModelMessage]) -> ModelRequest:
    for m in reversed(messages):
        if isinstance(m, ModelRequest):
            return m
    raise ValueError("no request")


def _tool_returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    req = _last_request(messages)
    return [p for p in req.parts if isinstance(p, ToolReturnPart)]


def _user_text(messages: list[ModelMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, ModelRequest):
            for p in m.parts:
                if isinstance(p, UserPromptPart) and isinstance(p.content, str):
                    return p.content
    return ""


def _parse_code_result(content: Any) -> dict[str, Any] | None:
    text = content if isinstance(content, str) else str(content)
    if "result:\n" not in text:
        return None
    try:
        data = json.loads(text.split("result:\n", 1)[1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _has_demo_sources(info: AgentInfo) -> bool:
    text = info.instructions or ""
    return all(f"- `{m}`:" in text for m in DEMO_MODULES) and any(
        t.name == "run_code" for t in info.function_tools
    )


def _today(info: AgentInfo) -> date:
    m = re.search(r"Today is (\d{4}-\d{2}-\d{2})", info.instructions or "")
    return date.fromisoformat(m.group(1)) if m else date.today()


_DISMISS_RE = re.compile(
    r"expected|known|not actionable|ignore|false positive|no action|not an issue|planned", re.I
)


def _dismissed_keys(instructions: str) -> dict[str, str]:
    """Insight keys the knowledge base or feedback marks as expected / not actionable."""
    out: dict[str, str] = {}
    for line in instructions.splitlines():
        if not _DISMISS_RE.search(line) and "not_useful" not in line:
            continue
        for key in re.findall(r"`([a-z0-9_\-]+:[a-z0-9_\-]+)`", line):
            out[key] = line.strip("- ").strip()
    return out


def _final(info: AgentInfo, output: Report | str) -> ModelResponse:
    """Finish with ``output``: a report (converted to document + findings) or a markdown document."""
    if not info.output_tools:
        text = output if isinstance(output, str) else output.headline
        return ModelResponse(parts=[TextPart(text)], model_name="demo")
    tool = info.output_tools[0]
    props = (tool.parameters_json_schema or {}).get("properties", {})
    payload = to_output(output) if isinstance(output, Report) else {"document": output, "findings": []}
    if "findings" not in props:
        payload.pop("findings", None)
    if "data" in props:
        payload["data"] = {}
    return ModelResponse(parts=[ToolCallPart(tool.name, payload)], model_name="demo")


def _pct(x: float) -> str:
    return f"{x * 100:+.0f}%"


def _money(x: float) -> str:
    return f"${x / 1000:,.0f}k"


# --------------------------------------------------------------------------- check


def _analyse(data: dict[str, Any], today: date, dismissed: dict[str, str]) -> Report:
    accounts = {a["id"]: a for a in data["accounts"]}
    signals: dict[str, Any] = data["signals"]
    deploys: list[dict[str, Any]] = data["deploys"]
    insights: list[Insight] = []
    health: dict[str, Health] = dict.fromkeys(accounts, Health.good)
    notes: dict[str, str] = dict.fromkeys(accounts, "No unusual signals")
    all_clear: list[str] = []

    for aid, sig in signals.items():
        acc = accounts[aid]
        renewal_days = (date.fromisoformat(acc["renewal_date"]) - today).days
        base = sig["usage_baseline"] or 1
        change = sig["usage_recent"] / base - 1
        tickets = sig["open_tickets"]
        urgent = [t for t in tickets if t[1] in ("urgent", "high")]
        neg = [t for t in urgent if t[2] <= -0.5]
        services = sig["services"]

        incident_svcs = [
            svc
            for svc, v in services.items()
            if v["err_recent"] > 0.02 and v["err_recent"] > 4 * max(v["err_before"], 0.001)
        ]

        # 1. churn risk: usage decline and/or unhappy escalations not explained by an incident
        if change <= -0.2 or (len(neg) >= 2 and not incident_svcs):
            sev = Severity.high
            if renewal_days <= 45 and change <= -0.2:
                sev = Severity.critical
            ev = [
                Evidence(
                    source="warehouse",
                    detail=f"Active users {sig['usage_recent']:.0f}/day over the last 3 days vs {base:.0f} on the same weekdays before ({_pct(change)}).",
                ),
            ]
            if neg:
                ev.append(
                    Evidence(
                        source="support",
                        detail=f'{len(neg)} open high/urgent tickets with negative sentiment, e.g. "{neg[0][3]}".',
                    )
                )
            slow = [(s, v) for s, v in services.items() if v["p95_recent"] > 2 * max(v["p95_before"], 1)]
            for s, v in slow:
                ev.append(
                    Evidence(
                        source="observability",
                        detail=f"{s} p95 latency {v['p95_recent']} ms vs {v['p95_before']} ms normally.",
                    )
                )
            if sig["nps"] is not None and sig["nps"] <= 6:
                ev.append(Evidence(source="support", detail=f'NPS {sig["nps"]}: "{sig["nps_comment"]}"'))
            ev.append(
                Evidence(
                    source="crm",
                    detail=f"{_money(acc['arr'])} ARR, renews in {renewal_days} days ({acc['renewal_date']}).",
                )
            )
            insights.append(
                Insight(
                    key=f"{aid}:churn-risk",
                    title=f"{acc['name']} is at risk ahead of renewal"
                    if renewal_days <= 60
                    else f"{acc['name']} engagement is dropping",
                    kind=InsightKind.risk,
                    severity=sev,
                    entity=acc["name"],
                    summary=(
                        f"Usage is down {abs(change) * 100:.0f}% and the account has escalated "
                        f"{len(neg)} unhappy tickets"
                        + (f" — with renewal in {renewal_days} days." if renewal_days <= 90 else ".")
                        + (
                            " The slowdown matches degraded performance on our side, so this is likely fixable."
                            if slow
                            else ""
                        )
                    ),
                    evidence=ev,
                    recommended_action=f"{acc['csm']} (CSM) to reach out today with a fix plan; prioritize the open escalations with engineering.",
                    confidence=0.85 if slow else 0.75,
                )
            )
            health[aid] = Health.critical
            notes[aid] = f"Usage {_pct(change)}, {len(neg)} escalations"

        # 2. incidents: error-rate spikes, correlated with deploys
        for svc in incident_svcs:
            v = services[svc]
            dep = next((d for d in deploys if d["service"] == svc), None)
            ev = [
                Evidence(
                    source="observability",
                    detail=f"{svc} error rate {v['err_recent'] * 100:.1f}% vs {v['err_before'] * 100:.1f}% before; p95 {v['p95_recent']} ms.",
                )
            ]
            if dep:
                ev.append(
                    Evidence(
                        source="observability",
                        detail=f"{svc} {dep['version']} deployed {dep['deployed_at']}: {dep['note']}.",
                    )
                )
            related = [t for t in tickets if t[1] in ("urgent", "high")]
            if related:
                ev.append(
                    Evidence(
                        source="support", detail=f'Customer reported it: "{related[0][3]}" ({related[0][0]}).'
                    )
                )
            insights.append(
                Insight(
                    key=f"{aid}:{svc}-errors",
                    title=f"{svc} failing for {acc['name']}" + (f" since {dep['version']}" if dep else ""),
                    kind=InsightKind.incident,
                    severity=Severity.high,
                    entity=acc["name"],
                    summary=(
                        f"Errors on {svc} jumped to {v['err_recent'] * 100:.1f}% for {acc['name']}"
                        + (f", starting right after release {dep['version']}" if dep else "")
                        + (". The customer has already noticed." if related else ".")
                    ),
                    evidence=ev,
                    recommended_action=(
                        f"Engineering: check {svc} {dep['version']} for a regression and consider a rollback."
                        if dep
                        else f"Engineering: investigate {svc}."
                    ),
                    confidence=0.9 if dep else 0.7,
                )
            )
            if health[aid] != Health.critical:
                health[aid] = Health.critical
                notes[aid] = f"{svc} errors {v['err_recent'] * 100:.1f}%"

        # 3. tracking / data quality: an event vanished while usage is stable
        if sig["event_drops"] and abs(change) < 0.1:
            d = sig["event_drops"][0]
            insights.append(
                Insight(
                    key=f"{aid}:tracking-gap",
                    title=f"'{d['event']}' tracking stopped for {acc['name']}",
                    kind=InsightKind.data_quality,
                    severity=Severity.medium,
                    entity=acc["name"],
                    summary=(
                        f"'{d['event']}' events dropped to {d['last']} (normally ~{d['prior_avg']}/day) while "
                        f"active users are stable ({_pct(change)}). Most likely broken tracking, not a usage drop — "
                        "but dashboards and health scores built on this event are now wrong."
                    ),
                    evidence=[
                        Evidence(
                            source="analytics",
                            detail=f"{d['event']}: {d['last']} yesterday vs ~{d['prior_avg']}/day.",
                        ),
                        Evidence(source="warehouse", detail=f"Active users {_pct(change)} vs baseline."),
                    ],
                    recommended_action="Check the tracking plan / SDK release for this event; annotate affected dashboards.",
                    confidence=0.8,
                )
            )
            if health[aid] == Health.good:
                health[aid] = Health.watch
                notes[aid] = f"{d['event']} tracking gap"

        # 4. expansion opportunity
        seat_ratio = acc["seats_used"] / acc["seats"]
        trends = sig["adoption"]["trend_30d"]
        rising = [k for k, v in trends.items() if str(v).startswith("up")]
        if seat_ratio >= 0.95 or rising:
            asks = [t for t in tickets if re.search(r"seat|sso|saml|upgrade", t[3], re.I)]
            ev = [
                Evidence(
                    source="crm",
                    detail=f"{acc['seats_used']}/{acc['seats']} seats used ({seat_ratio * 100:.0f}%), plan {acc['plan']}.",
                )
            ]
            if rising:
                ev.append(
                    Evidence(
                        source="analytics",
                        detail=f"{rising[0].replace('_', ' ')} adoption {trends[rising[0]]}.",
                    )
                )
            for t in asks[:2]:
                ev.append(Evidence(source="support", detail=f'"{t[3]}" ({t[0]})'))
            insights.append(
                Insight(
                    key=f"{aid}:expansion",
                    title=f"{acc['name']} is ready for an upsell",
                    kind=InsightKind.opportunity,
                    severity=Severity.medium if asks else Severity.low,
                    entity=acc["name"],
                    summary=(
                        f"{acc['name']} is at {seat_ratio * 100:.0f}% of seats"
                        + (f", {rising[0].replace('_', ' ')} usage is climbing" if rising else "")
                        + (" and they are asking for more seats / SSO." if asks else ".")
                    ),
                    evidence=ev,
                    recommended_action=f"{acc['csm']} to propose an upgrade (more seats, SSO on a higher plan).",
                    confidence=0.75,
                )
            )
            if health[aid] == Health.good:
                notes[aid] = "Expansion signal"

    # apply knowledge-base / feedback dismissals
    kept: list[Insight] = []
    dismissed_accounts: set[str] = set()
    for ins in insights:
        reason = dismissed.get(ins.key)
        if reason is None:
            kept.append(ins)
            continue
        if "not_useful" in reason and not _DISMISS_RE.search(reason):
            ins.severity = Severity.low
            ins.summary += " (Downgraded: earlier feedback said this was not useful.)"
            kept.append(ins)
        else:
            all_clear.append(f"{ins.title} — known/expected per knowledge base")
            aid = ins.key.split(":", 1)[0]
            dismissed_accounts.add(aid)
            if aid in health and health[aid] != Health.critical:
                health[aid] = Health.good
                notes[aid] = "Known issue (see knowledge base)"

    order = {s: i for i, s in enumerate(["critical", "high", "medium", "low", "info"])}
    kept.sort(key=lambda i: order[i.severity.value])

    for aid, h in health.items():
        if (
            h == Health.good
            and aid not in dismissed_accounts
            and not any(i.key.startswith(aid + ":") for i in kept)
        ):
            all_clear.append(f"{accounts[aid]['name']}: usage, tickets and service health normal")

    # blocks tailored to what was found
    blocks: list[Any] = []
    at_risk_arr = sum(accounts[i.key.split(":")[0]]["arr"] for i in kept if i.kind == InsightKind.risk)
    incidents = [i for i in kept if i.kind == InsightKind.incident]
    open_urgent = sum(
        len([t for t in s["open_tickets"] if t[1] in ("urgent", "high")]) for s in signals.values()
    )
    blocks.append(
        KpiBlock(
            items=[
                KpiItem(
                    label="ARR at risk", value=_money(at_risk_arr), sentiment="bad" if at_risk_arr else "good"
                ),
                KpiItem(
                    label="Customer-facing incidents",
                    value=str(len(incidents)),
                    sentiment="bad" if incidents else "good",
                ),
                KpiItem(
                    label="Open urgent tickets",
                    value=str(open_urgent),
                    sentiment="bad" if open_urgent > 3 else "neutral",
                ),
                KpiItem(label="Accounts checked", value=str(len(accounts))),
            ]
        )
    )
    blocks.append(
        EntityGridBlock(
            title="Customer health",
            items=[
                EntityStatus(entity=accounts[a]["name"], health=health[a], note=notes[a]) for a in accounts
            ],
        )
    )
    risk_ids = [i.key.split(":")[0] for i in kept if i.kind == InsightKind.risk]
    if risk_ids:
        aid = risk_ids[0]
        sig = signals[aid]
        blocks.append(
            TimeseriesBlock(
                title=f"{accounts[aid]['name']} — daily active users (21 days)",
                unit="users",
                series=[
                    Series(name="Active users", points=[Point(t=d, v=v) for d, v in sig["usage_series"]])
                ],
                highlight_from=sig["usage_series"][-3][0],
            )
        )
    esc = [
        [accounts[aid]["name"], t[0], t[1], t[3], t[4]]
        for aid, s in signals.items()
        for t in s["open_tickets"]
        if t[1] in ("urgent", "high")
    ]
    if esc:
        blocks.append(
            TableBlock(
                title="Open escalations",
                columns=["Customer", "Ticket", "Priority", "Subject", "Opened"],
                rows=esc,
            )
        )

    top = kept[0] if kept else None
    overall = (
        Health.critical
        if any(i.severity in (Severity.critical, Severity.high) for i in kept)
        else Health.watch
        if kept
        else Health.good
    )
    if top is None:
        headline = "All customers look healthy today."
    elif len(kept) == 1:
        headline = f"{top.title}."
    else:
        others = len(kept) - 1
        headline = f"{top.title}; {others} other item{'s' if others > 1 else ''} need{'' if others > 1 else 's'} attention."
    tldr = [f"{i.title}: {i.recommended_action}" for i in kept[:5]] or ["No action needed today."]
    return Report(
        headline=headline,
        health=overall,
        tldr=tldr,
        insights=kept,
        blocks=blocks,
        all_clear=all_clear,
    )


_NOT_SUPPORTED_DOC = (
    "# No LLM configured\n\nThe offline demo model only understands the demo data sources. Set "
    "`ANTHROPIC_API_KEY` (or `OPENAI_API_KEY` / `OPEN_CHECKER_DEFAULT_MODEL`) and restart to work with your "
    "own sources.\n"
)


def _not_supported_report() -> Report:
    return Report(
        headline="No LLM configured: the offline demo model only understands the demo data sources.",
        health=Health.unknown,
        tldr=[
            "Set ANTHROPIC_API_KEY (or OPENAI_API_KEY / OPEN_CHECKER_DEFAULT_MODEL) and restart to analyse your own sources.",
        ],
    )


def _check(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    returns = _tool_returns(messages)
    if not returns:
        if not _has_demo_sources(info):
            return _final(info, _not_supported_report() if info.output_tools else _NOT_SUPPORTED_DOC)
        return ModelResponse(
            parts=[
                TextPart("Pulling all five sources in one sandboxed script and correlating per customer."),
                ToolCallPart("run_code", {"code": CHECK_SCRIPT}),
            ],
            model_name="demo",
        )
    data = _parse_code_result(returns[-1].content)
    if data is None:
        return _final(
            info,
            Report(
                headline="The analysis script failed; see the run trace for details.",
                health=Health.unknown,
                tldr=[str(returns[-1].content)[:300]],
            ),
        )
    instructions = info.instructions or ""
    return _final(info, _analyse(data, _today(info), _dismissed_keys(instructions)))


# --------------------------------------------------------------------------- training


def _explore(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    returns = _tool_returns(messages)
    if not returns:
        if not _has_demo_sources(info):
            return _final(info, _NOT_SUPPORTED_DOC)
        return ModelResponse(parts=[ToolCallPart("run_code", {"code": TRAINING_SCRIPT})], model_name="demo")
    if returns[-1].tool_name == "propose_change":
        outcomes = [r.content for r in returns if r.tool_name == "propose_change"]
        return _final(
            info,
            "# What I learned\n\n"
            f"Explored 5 sources and proposed {len(outcomes)} knowledge updates: a baselines table, a profile per "
            "customer and a guide to the data sources.\n\n"
            + "\n".join(f"- {o}" for o in outcomes)
            + "\n\n## Open questions for the team\n\n"
            "- Which accounts are strategic and deserve a lower threshold?\n"
            "- Are there planned events (migrations, holidays) that explain usage changes?\n",
        )
    data = _parse_code_result(returns[-1].content)
    if data is None:
        return _final(info, "# Exploration failed\n\nSee the run trace for details.\n")
    learnings: list[LearningProposal] = []
    rows = [
        "| Account | Weekday DAU | Weekend DAU | Typical error rate | Typical p95 | Tickets / 30d |",
        "|---|---|---|---|---|---|",
    ]
    for a in data["accounts"]:
        b = data["baselines"][a["id"]]
        errs = [v["err"] for v in b["services"].values()]
        p95 = [v["p95"] for v in b["services"].values()]
        rows.append(
            f"| {a['name']} (`{a['id']}`) | {b['weekday_active_users']} | {b['weekend_active_users']} | "
            f"{max(errs) * 100:.1f}% | {max(p95)} ms | {b['tickets_30d']} |"
        )
    learnings.append(
        LearningProposal(
            page="baselines.md",
            title="Baselines",
            content=(
                f"## Baselines learned {_today(info).isoformat()}\n"
                "Computed from days 7–27 before training (current anomalies excluded). Weekend usage is "
                "roughly half of weekday usage for every account — compare like with like.\n\n"
                + "\n".join(rows)
            ),
            reason="Training: establish what normal looks like so checks can tell normal from odd.",
        )
    )
    for a in data["accounts"]:
        b = data["baselines"][a["id"]]
        ev = ", ".join(f"{k} ≈ {v}/day" for k, v in b["events_per_day"].items())
        learnings.append(
            LearningProposal(
                page=f"customers/{a['id']}.md",
                title=a["name"],
                content=(
                    f"## Profile (learned {_today(info).isoformat()})\n"
                    f"- Account id: `{a['id']}` · Segment: {a['segment']} · Plan: {a['plan']}\n"
                    f"- ARR {_money(a['arr'])} · Seats {a['seats_used']}/{a['seats']} · Renewal {a['renewal_date']}\n"
                    f"- CSM: {a['csm']}\n"
                    f"- Normal usage: ~{b['weekday_active_users']} active users on weekdays, ~{b['weekend_active_users']} on weekends\n"
                    f"- Normal event volume: {ev}"
                ),
                reason="Training: customer context and per-customer baseline.",
            )
        )
    sources = [ln for ln in (info.instructions or "").splitlines() if ln.startswith("- `")]
    learnings.append(
        LearningProposal(
            page="data-sources.md",
            title="Data sources",
            content="## What each source is good for\n"
            + "\n".join(sources[:20])
            + ("\n\nJoin key across all sources: `account_id` (as in the CRM)."),
            reason="Training: document the sources and how they connect.",
        )
    )
    return ModelResponse(
        parts=[
            ToolCallPart(
                "propose_change",
                {"path": lp.page, "content": lp.content, "reason": lp.reason, "mode": "append"},
            )
            for lp in learnings
        ],
        model_name="demo",
    )


# --------------------------------------------------------------------------- chat

_REMEMBER_RE = re.compile(
    r"\b(remember|note that|keep in mind|fyi|for the record|expected|known issue|not actionable|false positive|ignore)\b",
    re.I,
)


def _account_ids_in(text: str, instructions: str) -> list[str]:
    ids = []
    for aid in ("brightline", "copperleaf", "dunmore", "everfield", "fablewood", "granite"):
        if aid in text.lower():
            ids.append(aid)
    if not ids:
        m = re.search(r"from the finding `([a-z0-9_\-]+):", instructions)
        if m:
            ids.append(m.group(1))
    return ids


_KEY_RE = re.compile(r"`([a-z0-9_\-]+:[a-z0-9_\-]+)`")


def _remember_call(text: str, instructions: str, ids: list[str], today: date) -> ToolCallPart:
    """Persist what the user said: a rule when it dismisses a finding, otherwise a fact."""
    m = _KEY_RE.search(text) or re.search(r"from the finding `([a-z0-9_\-]+:[a-z0-9_\-]+)`", instructions)
    key = m.group(1) if m else None
    said = re.sub(r"\s+", " ", text.split("Correction:", 1)[-1].split("Please persist", 1)[0]).strip(" >")
    if key and re.search(
        r"expected|known|not actionable|false positive|ignore|not an issue|planned", text, re.I
    ):
        body = f"Don't report `{key}` as an issue — it is expected: {said}"
        return ToolCallPart(
            "propose_change",
            {
                "path": f"rules/{key.replace(':', '-')}.md",
                "content": body,
                "mode": "replace",
                "reason": "The team said this finding is expected / not actionable.",
            },
        )
    page = f"customers/{ids[0]}.md" if ids else "notes.md"
    note = f"- {today.isoformat()}: {said}" + (f" (re finding `{key}`)" if key else "")
    return ToolCallPart(
        "propose_change",
        {"path": page, "content": note, "mode": "append", "reason": "Shared by the team in a conversation."},
    )


def _chat(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    instructions = info.instructions or ""
    returns = _tool_returns(messages)
    text = _user_text(messages)
    ids = _account_ids_in(text, instructions)
    if returns:
        ret = returns[-1]
        if ret.tool_name == "propose_change":
            return ModelResponse(
                parts=[
                    TextPart(
                        f"Got it. {ret.content} Approved changes are used by every agent from the next run on."
                    )
                ],
                model_name="demo",
            )
        data = _parse_code_result(ret.content)
        if data is None:
            return ModelResponse(
                parts=[TextPart(f"I couldn't fetch the data: {ret.content}")], model_name="demo"
            )
        return ModelResponse(parts=[TextPart(_describe_account(data))], model_name="demo")

    if _REMEMBER_RE.search(text) and any(t.name == "propose_change" for t in info.function_tools):
        return ModelResponse(parts=[_remember_call(text, instructions, ids, _today(info))], model_name="demo")
    if ids and any(t.name == "run_code" for t in info.function_tools) and _has_demo_sources(info):
        return ModelResponse(
            parts=[ToolCallPart("run_code", {"code": _account_script(ids[0])})], model_name="demo"
        )
    return ModelResponse(
        parts=[
            TextPart(
                "I'm the offline demo analyst, so my answers are limited. Ask me about a customer "
                "(e.g. *\"what's going on with Copperleaf?\"*) and I'll pull their data across all sources, "
                'or tell me something to remember (e.g. *"FYI: the Everfield tracking gap is expected, they '
                'migrate their SDK"*). Configure a real model for open-ended questions.'
            )
        ],
        model_name="demo",
    )


def _describe_account(data: dict[str, Any]) -> str:
    acc = data["account"]
    usage = data["usage"]
    first, last = usage[0][1], usage[-1][1]
    lines = [
        f"### {acc['name']}",
        f"**{acc['plan']}** · ARR {_money(acc['arr'])} · seats {acc['seats_used']}/{acc['seats']} · renews {acc['renewal_date']} · CSM {acc['csm']}",
        "",
        f"- **Usage:** {first} → {last} active users over 14 days ({_pct(last / max(first, 1) - 1)}).",
    ]
    tickets = data["tickets"]
    if tickets:
        lines.append(
            f"- **Tickets (14d):** {len(tickets)}, {sum(t['status'] == 'open' for t in tickets)} open:"
        )
        for t in tickets[:4]:
            lines.append(f"  - {t['id']} [{t['priority']}] {t['subject']} ({t['status']})")
    else:
        lines.append("- **Tickets (14d):** none")
    worst = data["worst_service_days"]
    if worst:
        w = worst[0]
        lines.append(
            f"- **Worst service day:** {w['service']} on {w['date']}: {w['error_rate'] * 100:.1f}% errors, p95 {w['p95_ms']} ms"
        )
    for e in data["errors"][:3]:
        lines.append(f"- **Error:** `{e['message']}` ×{e['count']} since {e['first_seen']}")
    trend = {k: v for k, v in data["adoption"]["trend_30d"].items() if v != "flat"}
    if trend:
        lines.append(
            "- **Adoption trends:** " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in trend.items())
        )
    lines += ["", "_Sources: crm, warehouse, support, observability, analytics (one sandboxed script)._"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- factory


def _triage(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    returns = _tool_returns(messages)
    text = _user_text(messages)
    ids = _account_ids_in(text, info.instructions or "")
    if not returns:
        if not ids or not _has_demo_sources(info):
            return _final(info, "# Triage\n\nNothing I can investigate offline in this input.\n")
        return ModelResponse(
            parts=[ToolCallPart("run_code", {"code": _account_script(ids[0])})], model_name="demo"
        )
    data = _parse_code_result(returns[-1].content)
    if data is None:
        return _final(info, f"# Triage\n\nCouldn't fetch the data: {returns[-1].content}\n")
    acc = data["account"]
    return _final(
        info,
        f"# Triage brief: {acc['name']}\n\n"
        + _describe_account(data).split("\n", 1)[1]
        + "\n\n## Next steps\n\n"
        f"1. {acc['csm']} (CSM) calls the customer today and acknowledges the open escalations.\n"
        "2. Engineering confirms the root cause and an ETA for the fix.\n"
        "3. Agree on a follow-up date before the renewal conversation.\n",
    )


# --------------------------------------------------------------------------- customer success


def _code_data(messages: list[ModelMessage]) -> dict[str, Any] | None:
    """The latest analysis-code result anywhere in the conversation (it survives approval pauses)."""
    for m in reversed(messages):
        if isinstance(m, ModelRequest):
            for p in m.parts:
                if isinstance(p, ToolReturnPart) and p.tool_name == "run_code":
                    data = _parse_code_result(p.content)
                    if data is not None:
                        return data
    return None


def _task_for(report: Report, data: dict[str, Any], today: date) -> dict[str, Any] | None:
    top = next(
        (i for i in report.insights if i.severity == Severity.critical and i.key.endswith(":churn-risk")),
        None,
    )
    if top is None:
        return None
    aid = top.key.split(":", 1)[0]
    acc = next((a for a in data["accounts"] if a["id"] == aid), None)
    if acc is None:
        return None
    return {
        "account_id": aid,
        "owner": acc["csm"],
        "title": f"Call {acc['name']} before the renewal: {top.title}"[:140],
        "due": (today + timedelta(days=2)).isoformat(),
    }


def _csm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Like the check, then asks to create a CRM task for the top renewal risk (a call that needs approval)."""
    returns = _tool_returns(messages)
    data = _code_data(messages) if returns else None
    if data is None:
        return _check(messages, info)
    today = _today(info)
    report = _analyse(data, today, _dismissed_keys(info.instructions or ""))
    answered = [r for r in returns if r.tool_name == "call_tool"]
    if answered:
        outcome = str(answered[-1].content)
        m = re.search(r'"task_id": "([^"]+)"', outcome)
        if m:
            report.tldr.append(f"Created CRM follow-up task {m.group(1)} for the renewal risk.")
        else:
            report.tldr.append(f"No CRM follow-up task was created: {outcome[:200]}")
        return _final(info, report)
    can_write = "log_task" in (info.instructions or "") and any(
        t.name == "call_tool" for t in info.function_tools
    )
    task = _task_for(report, data, today) if can_write else None
    if task is None:
        return _final(info, report)
    return ModelResponse(
        parts=[
            TextPart("The top renewal risk needs an owner today: asking to create a CRM task."),
            ToolCallPart(
                "call_tool",
                {
                    "source": "crm",
                    "tool": "log_task",
                    "args": task,
                    "reason": f"Critical renewal risk: make sure {task['owner']} follows up by {task['due']}.",
                },
            ),
        ],
        model_name="demo",
    )


# --------------------------------------------------------------------------- reflection

_FEEDBACK_RE = re.compile(r"^- finding `([^`]+)` \[[a-z]+\] (.*?) \[.*?\] — team rated it not_useful: (.+)$")
_CORRECTION_RE = re.compile(r"^- correction from the team(?: on \"(.*?)\")?: (.+)$")
_OWN_RULE_RE = re.compile(r"^- (rules/[^:]+\.md): (.+)$")


def _section(text: str, heading_prefix: str) -> str:
    m = re.search(rf"^## {re.escape(heading_prefix)}.*?\n(.*?)(?=^## |^# |\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def _reflect(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Turns repeated feedback, corrections and agent-specific rules into a better approach."""
    text = info.instructions or ""
    returns = _tool_returns(messages)
    if returns:
        done = "\n".join(f"- {r.content}" for r in returns)
        return _final(
            info,
            "# Reflection\n\n## What I changed or proposed\n\n" + done + "\n\n"
            "## Left alone\n\nEverything else in my approach still matches the feedback. My goal is the "
            "team's: I didn't touch it.\n",
        )
    lessons: list[str] = []
    notes: list[str] = []
    for line in text.splitlines():
        if m := _FEEDBACK_RE.match(line.strip()):
            notes.append(m.group(3).strip())
            lessons.append(f"Before reporting `{m.group(1)}` again, take into account: {m.group(3).strip()}")
    for line in text.splitlines():
        m = _CORRECTION_RE.match(line.strip())
        if m and not any(m.group(2).strip() in n for n in notes):  # a rating's note is also a correction
            lessons.append(m.group(2).strip())
    own_rules = [
        (m.group(1), m.group(2).strip())
        for line in _section(text, "Rules that apply only to you").splitlines()
        if (m := _OWN_RULE_RE.match(line.strip()))
    ]
    lessons += [body for _, body in own_rules]
    runs = len(re.findall(r"^### Run \d+", text, re.M))
    if not lessons:
        return _final(
            info,
            f"# Reflection\n\nI reviewed {runs} run(s) since my last reflection. No feedback, corrections or "
            "agent-specific rules point to a better approach, so I changed nothing.\n",
        )
    approach = _section(text, "Your approach")
    steps: list[str] = []
    for ln in approach.splitlines():
        if re.match(r"^\d+\.", ln):
            steps.append(re.sub(r"^\d+\.\s*", "", ln).strip())
        elif steps and ln.strip():  # a wrapped step continues on the next line
            steps[-1] += " " + ln.strip()
    known = {s.lower() for s in steps}
    steps += [ls for ls in dict.fromkeys(lessons) if ls.lower() not in known]
    new_approach = "\n".join(f"{i}. {st}" for i, st in enumerate(steps, 1))
    parts: list[Any] = [
        ToolCallPart(
            "update_approach",
            {
                "approach": new_approach,
                "reason": f"Reflection over {runs} run(s): fold the team's feedback and my own rules into the steps "
                "I follow, so they hold in every run.",
            },
        )
    ]
    parts += [
        ToolCallPart(
            "propose_change",
            {
                "path": path,
                "content": "",
                "mode": "delete",
                "reason": "Now a step of my approach; one place instead of two.",
            },
        )
        for path, _ in own_rules
    ]
    return ModelResponse(parts=parts, model_name="demo")


def _generic(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return _final(
        info,
        "# Offline demo model\n\nThis agent's instructions need a real model. Set `ANTHROPIC_API_KEY` (or "
        "`OPENAI_API_KEY` / `OPEN_CHECKER_DEFAULT_MODEL`) and restart. The demo model only runs the built-in "
        "presets (customer success, check, explore, triage, analyst) on the demo data.\n",
    )


HN_ENDPOINTS = [
    {
        "name": "top_stories",
        "method": "GET",
        "path": "/topstories.json",
        "description": "IDs of the current top stories (up to 500), best first",
    },
    {
        "name": "best_stories",
        "method": "GET",
        "path": "/beststories.json",
        "description": "IDs of the best recent stories",
    },
    {
        "name": "item",
        "method": "GET",
        "path": "/item/{id}.json",
        "description": "One story or comment: title, url, score, by, time, descendants (comment count), kids",
        "params": {"id": {"type": "integer", "description": "Item id", "required": True}},
    },
]

HN_GOAL = """\
I want to keep up with what the tech community is excited about without reading Hacker News all day.

1. The trends: which topics come up again and again in today's top stories, and how strongly.
2. The few articles really worth my time: high score *and* lively discussion, or unusually original.
3. Short and skimmable: a reader should get it in two minutes."""

HN_APPROACH = """\
1. Fetch the top 60 story IDs with `hackernews.top_stories`, then the stories themselves with
   `hackernews.item`, in parallel (code mode).
2. Keep stories (type 'story') with a title; note score, comments (`descendants`), age and domain.
3. Group titles into 3–6 topics (e.g. AI, programming languages, security, startups, hardware) and
   rank topics by story count and total score.
4. Pick 3–5 especially interesting articles: high score with many comments, or a surprising/original
   topic. Say in one line why each is worth reading and link it.
5. Write a short digest: a trends table (panel) and the picks, with links to the article and the
   discussion (https://news.ycombinator.com/item?id=<id>)."""


def _builder(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Scripted setup assistant: knows how to set up the Hacker News example, nothing else."""
    text = _user_text(messages).lower()
    returns = _tool_returns(messages)
    if not re.search(r"hacker ?news|\bhn\b", text):
        return ModelResponse(
            parts=[
                TextPart(
                    "I'm the offline demo model, so I can only set up one example: try *\"an agent that uses the "
                    'Hacker News API to summarize the latest trends and share especially interesting articles"*. '
                    "For anything else, add a model provider under **Models & keys** and ask me again."
                )
            ],
            model_name="demo",
        )
    done = {
        r.tool_name
        for m in messages
        if isinstance(m, ModelRequest)
        for r in m.parts
        if isinstance(r, ToolReturnPart)
    }
    if "save_source" not in done and "hackernews` (" not in (info.instructions or ""):
        call = ToolCallPart(
            "save_source",
            {
                "name": "hackernews",
                "description": "Hacker News public API (no key): top stories, items",
                "kind": "http",
                "base_url": "https://hacker-news.firebaseio.com/v0",
                "endpoints": HN_ENDPOINTS,
            },
        )
        return ModelResponse(
            parts=[TextPart("Setting up the Hacker News API as a source."), call], model_name="demo"
        )
    if "try_source" not in done:
        return ModelResponse(
            parts=[ToolCallPart("try_source", {"source": "hackernews", "tool": "top_stories"})],
            model_name="demo",
        )
    if "save_agent" not in done:
        last = returns[-1].content if returns else ""
        ok = isinstance(last, str) and re.match(r"\s*\[\s*\d", last) is not None
        note = "The API answers." if ok else f"Note: trying the API returned: {str(last)[:200]}"
        call = ToolCallPart(
            "save_agent",
            {
                "slug": "hn-trends",
                "name": "Hacker News trends",
                "description": "Daily digest of what's trending on Hacker News, with the articles worth reading.",
                "goal": HN_GOAL,
                "approach": HN_APPROACH,
                "sources": ["hackernews"],
                "schedule": "0 7 * * *",
                "findings": False,
                "code": True,
                "reason": "New agent: a daily Hacker News trend digest, as asked.",
            },
        )
        return ModelResponse(parts=[TextPart(note), call], model_name="demo")
    return ModelResponse(
        parts=[
            TextPart(
                "Done:\n\n- **Source `hackernews`**: the public Hacker News API (top stories, best stories, "
                'items), tried and working.\n- **Agent draft "Hacker News trends"**: its goal is what you '
                "care about (trends, the few articles worth reading, short), its approach is 5 steps, and it "
                "runs daily at 07:00 UTC.\n\nAccept the draft above, then press **Run now** on the agent. "
                "Writing the digest needs a real model (the offline demo model can't read arbitrary data): "
                "add one under **Models & keys**."
            )
        ],
        model_name="demo",
    )


_RUNS = {"check": _check, "csm": _csm, "explore": _explore, "triage": _triage, "reflect": _reflect}


def demo_model(preset: str) -> FunctionModel:
    """A scripted model for the given agent preset; conversations (text output) always use the chat logic."""

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if preset == "builder":
            return _builder(messages, info)
        if not info.output_tools:
            return _chat(messages, info)
        return _RUNS.get(preset, _generic)(messages, info)

    return FunctionModel(fn, model_name="demo")
