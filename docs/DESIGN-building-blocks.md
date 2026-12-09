# Redesign: building blocks instead of a predefined product

Status: implemented, 2026-12-09 (all five steps of the suggested order). Where the
implementation differs or simplifies, see [ASSUMPTIONS.md](ASSUMPTIONS.md).

Update (same day): agents are now goal-based — a human-owned `## Goal` and a learned
`## Approach` — every agent reflects on its own work ("dreaming", replacing the reflection
preset below), and tool calls set to *ask* pause the run and resume it once decided. See the
README and ARCHITECTURE for the current behavior.

## The problem with the MVP

The MVP decides too much on your behalf. What a run is, how it thinks, what it outputs and how
it learns are all hard-coded in Python:

| Decided in code | Where | Effect |
| --- | --- | --- |
| Three fixed "modes" (`check`, `training`, `chat`), each with a hard-coded role prompt | `runtime/agent.py` `_ROLE` | You can't define a new kind of agent, such as a weekly churn review, an incident triage or a "compare two releases" job, without changing code. |
| A hard-coded report style guide ("busy reader, two minutes", "1–4 blocks", …) | `_REPORT_STYLE` | Every output reads the same, whatever you or your audience want. |
| A fixed output schema: `Report`, with `Health`, `Severity`, `InsightKind` enums and five block types | `domain.py` | The agent can only say what that schema allows. |
| A flow is "instructions + audience + cron" | `models.Flow` | There is nothing else to configure: no tool permissions, no inputs, no chaining, no triggers other than cron. |
| Learning means "append a note to a wiki page", and only in reports and chat | `knowledge/wiki.py`, `remember` | The AI can't propose changes to *how it works*, only add facts. You can't express rules such as "never flag X" except as prose. |
| Feedback is 👍/👎 plus a note on an insight | `routes_flows.py` | You can't comment on a sentence, a number, a step of the trace or a wrong tool call. |
| No way to check that a change made things better | — | Evolution has no guardrail. Reviewing diffs is the only control, and you can't see the effect of a diff before accepting it. |

None of this is wrong as a *default*. The mistake is that it isn't one: it is the only option.

## Principles

1. **Few primitives, composed.** Each primitive is small and independently useful; products
   (the "daily customer check") are built *from* them, as editable presets, not *into* them.
2. **Everything that shapes behavior is editable text with history.** You steer through
   instructions, playbooks, rules and knowledge, using the same kind of page, the same review
   and the same undo.
3. **The AI can propose changes to anything it is allowed to, and you decide what it may
   change without asking.** Evolution and control are one mechanism with an autonomy setting.
4. **Changes are judged by evidence, not by reading diffs alone.** Your test cases are the
   referee: a proposed change shows its effect on them before you accept it.
5. **Structure is opt-in.** Free-form output works by default; when you want something
   trackable, such as findings with states, a schema or a metric, you add it.

## The primitives

```
          ┌──────────── Knowledge (pages: facts · playbooks · rules) ◄──── proposals ◄─┐
          │                      ▲ steer (edit, review, undo)                          │
          ▼                      │                                                      │
Trigger ─► Agent ─(tools: sources, code, knowledge, other agents)─► Run ─► Output ─► Feedback
 cron       │  instructions · sources · skills · model · policy          │ trace     findings  comments
 manual     │                                                            │           documents corrections
 webhook    └──────────────────────────── Evals (cases + expectations) ◄─┘
 agent
```

### 1. Source (keep as is)

MCP server, REST API or demo. These are the capabilities. One addition: **tool-level
permissions** (read / write / blocked), so a source with write tools, such as creating a
ticket or posting to Slack, can be connected safely.

### 2. Knowledge page (generalize the wiki)

Still markdown with revisions and proposals, but pages gain a **kind**:

- **fact**: what we know (customers, baselines, known issues). This is today's wiki.
- **playbook / skill**: *how* to do something ("how to investigate a usage drop", "how we write
  for execs"). Agents load these on demand, by name, like skills.
- **rule**: short, binding statements the runtime always injects ("never flag Everfield's
  tracking until 2027-01-15", "ARR below $20k is never critical"). These are what you use for hard
  steering. They can have an expiry date and a scope (all agents, or one agent).

The hard-coded `_ROLE` and `_REPORT_STYLE` become **default playbook pages** created with a
project. You can read, edit and revert them, and the AI can propose changes to them.

### 3. Agent (replaces Flow and the three modes)

An agent definition is just:

- **instructions**: markdown, editable, versioned (the same mechanism as pages);
- **sources and tools** it may use;
- **skills**: which playbooks it loads up front and which it may look up;
- **model**, plus limits (requests, tool calls, time, cost);
- **policy**: what it may do without asking (see *Control* below);
- **output**: free markdown by default; optionally *findings* tracking and/or a JSON schema.

"Daily customer health", "training", "drill-down chat" and "incident triage" become **presets**:
ordinary agents you can copy and edit. A chat is an agent run that you talk to. Training is an
agent whose instructions say "explore and propose knowledge".

### 4. Trigger

This is separate from the agent, so the same agent can run on cron, manually, by webhook
(a deploy or an alert), or **from another agent**. For example, the daily check hands each
critical finding to a triage agent.

### 5. Run and trace (keep)

Every step is recorded and can be replayed. Runs become the unit that feedback and evals
point at.

### 6. Output: documents and findings

- **Document**: markdown plus embedded components (`chart`, `table`, `kpi`, `entity-grid`,
  `finding`, …). The current block types become a *component library* the agent can use
  anywhere in its text, instead of a fixed report layout. A briefing is just a document
  written according to the "exec briefing" playbook.
- **Finding** (opt-in, a generalized insight): key, title, body, evidence, plus **user-defined
  labels** instead of fixed severity/kind enums. Continuity (new / ongoing / resolved) and
  feedback keep working.

### 6b. What we take from Grafana: data frames, queries, panels, dashboards

Grafana is the best example of "simple building blocks, endless results", and its model fits
here almost one to one:

| Grafana | Here | Why it matters |
| --- | --- | --- |
| Data source plugins with one query interface | **Sources** (MCP / REST) | Already true. |
| Every query returns a **data frame** (typed columns) | **Every tool or code-mode result can be returned as a frame** | This separates data from visualization: any frame can go into any visualization, a table, a check or an agent. Today each of our block types carries its own data shape, which is why they feel fixed. |
| **Query** (+ transformations) | **Saved query**: a parameterized tool call or code-mode script that returns frames | Reusable by people, panels, agents and evals alike. |
| **Panel** = query + visualization + field config (units, thresholds, colors) | **Panel**: the same | A small set of visualizations (time series, bar, stat, table, status grid, text) covers almost everything once they all read frames. |
| **Dashboard** = panels + **variables** (`$customer`) | **Dashboard** with variables | This *is* the original use case: "go through each customer's dashboards". One dashboard with a `$customer` variable, and the agent iterates over its values. |
| Explore | **Ask** / drill-down | The same thing, conversational. |
| Alert rules on queries | Simple threshold checks on queries | These stay deterministic and cheap. The agent handles what thresholds can't. |
| Dashboards as versioned JSON | Dashboards and panels as versioned definitions | Same review, undo and proposal flow as knowledge. |

What we add on top of Grafana is the AI as a **user of the same blocks**:

- **The agent reads dashboards.** "Check the customer-health dashboard for every customer"
  means: run its panels' queries for each value of `$customer`, compare against knowledge, and
  report what is odd. The panels you built are the checklist, so your judgement about *what to
  look at* steers the agent directly.
- **The agent writes panels, not pictures.** A chart in a briefing is a panel definition (query
  plus visualization) rather than baked-in numbers. It stays live, can be re-run and opened
  full size, and **you can save it to a dashboard** with one click. A frozen snapshot is kept
  with the run, so the briefing still shows what the agent saw.
- **The agent proposes dashboard changes** ("add a panel for export latency per customer;
  it explained 2 of the last 3 churn risks"), reviewed like any other proposal.
- **People can build panels by hand**, through a query editor over the same sources with
  visualization options. No AI is needed for that.

We should **not rebuild Grafana**. Teams that already have Grafana (or Metabase, Looker, …)
should connect it as a source: Grafana has an official MCP server. Their existing dashboards
then become the agent's checklist. Our own panels stay deliberately small: a handful of
visualizations over frames, enough to build views, show evidence and keep what the agent
found.

### 7. Feedback (generalize)

Comment on **anything**: a finding, a sentence of a document, a number, a trace step. A comment
is either a question (it opens a chat, which is the drill-down) or a correction. The AI turns
corrections into proposals for the right kind of page: a fact, a rule or a playbook edit.

### 8. Eval (new; this is where your test cases go)

An eval case is:

- **input**: a frozen snapshot of the source data (recorded from a real run, or hand-made), or
  live sources, plus an optional prompt;
- **expectations**, in plain language and/or checks: "must flag Copperleaf as a churn risk",
  "must not flag Everfield", "mentions the 2.14.0 deploy", "uses at most 20 tool calls";
- **graded** by deterministic checks where possible, and by an LLM judge otherwise.

Evals are used in three places:

1. on demand ("does this agent still do the right thing?");
2. **on every proposal** for instructions, playbooks or rules ("with this change: 9/10 cases
   pass, was 8/10; case 4 regressed");
3. as a gate for auto-apply (see below).

Any real run or chat can become an eval case with one click: "this was right, keep it that
way" or "this was wrong, it should have said …". That is the main way the case set grows.

## Control: an autonomy setting per kind of change

A policy decides, for each agent, what it may change and how:

| Change | Suggest (default) | Auto if evals pass | Auto |
| --- | --- | --- | --- |
| Facts (knowledge) | ✓ | | |
| Rules | ✓ | | |
| Playbooks and own instructions | ✓ | | |
| Write tools on sources (tickets, messages) | ask every time | | |

You can tighten or loosen each row. Everything stays reversible: each change is a revision,
and a change applied automatically shows up in a "what changed and why" feed with undo.

## How the AI evolves within that

- **Inline proposals**: during any run, the agent can propose facts, rules or playbook edits,
  with the reason and the run that motivated them (today's `remember`, generalized).
- **Reflection** (a preset agent, scheduled weekly or run on demand): it reads recent runs,
  feedback and eval failures, and proposes consolidated changes ("3 of your corrections say the
  same thing; here is one rule instead"; "this playbook step never helps, remove it?"). Each
  proposal comes with its eval delta.
- **Pruning**: the same agent flags stale or contradicting knowledge, and expired rules.

## What we keep from the MVP

Sources (MCP, HTTP), code mode (Monty), the knowledge store with proposals and revisions, run
tracing, the scheduler, finding continuity by stable keys, and the UI components (charts,
diffs, chat). The current block types become the first panel visualizations, reading frames
instead of their own data shapes. This is mostly a re-cut of the core model, not a rewrite.

What goes: the `Mode` literal, `_ROLE` and `_REPORT_STYLE` in code, the fixed `Report` schema
as the only output, and the deterministic demo model as anything more than a test fixture.
With real model access, the demo should be **recorded sources plus eval cases**, not a fake LLM.

## Suggested order

1. **Agent and playbook pages**: move roles and the style guide into editable default pages;
   Flow becomes Agent with instructions, sources, skills, model, limits and free/finding/schema
   output; presets replace the modes. *Result: you can build new kinds of agents without
   code.*
2. **Evals**: record source snapshots from runs; eval cases with expectations; a runner and a
   judge; "save this run as a test case". *Result: your real test cases plug in here.*
3. **Rules, policy and eval-gated proposals**: rules always injected, with expiry; the autonomy
   policy; every proposal shows its eval delta.
4. **Frames, queries, panels and dashboards** (with variables); documents embed panels;
   "save to dashboard"; the agent can iterate a dashboard over a variable. Comment-anywhere
   feedback.
5. **Triggers** (webhook, agent→agent) and the **reflection** preset.

## What would help from your side

For each real test case, ideally:

- **which sources** it needs, and either access (MCP/API) or an export of the data as it was
  on a given day;
- **the task as you'd give it to a colleague** ("check our top 20 customers every morning");
- **what a good answer contains, and what it must not contain**: the things a human found or
  dismissed that day, and why;
- **what you'd want to steer afterwards**: thresholds, tone, which customers matter, …

Even 3–5 cases like that are enough to make step 2 concrete and to calibrate a real model.
