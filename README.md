# open-checker

**Agents for your data, built from simple blocks.** open-checker is a vendor-agnostic runtime
and UI for context-aware autonomous agents that work across your tools — data warehouse,
product analytics, support desk, observability, anything with an MCP server or a REST API.

There is no fixed product shape to fit into. Instead there are a few building blocks you
combine, and that the AI can improve under your control:

```
 Sources (MCP / REST)  ──►  queries ──► panels ──► dashboards        (Grafana-style, with variables)
        │                        ▲
        ▼                        │ embed
 Agents (instructions + skills + rules + tools + triggers + policy) ──► documents, findings, data
        ▲        │ propose changes                       │
        │        ▼                                        ▼
 Workspace files (facts, playbooks, rules, agents,   comments · corrections · feedback
 dashboards, queries, test cases) ◄── review / tests (eval replay) ── your decision
```

## Quick start

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js ≥ 22 (only to build the UI).

```bash
uv sync
(cd frontend && npm install && npm run build)    # builds the UI into frontend/dist

# optional: a real model (any pydantic-ai provider works, see "How agents work")
export ANTHROPIC_API_KEY=...

uv run open-checker serve                         # http://127.0.0.1:8000
```

Open the app and click **Load demo project**. Without an API key everything still works, using an
offline, deterministic demo model that only understands the demo sources.

A tour of the demo (a fictional B2B SaaS, six customers, five systems, four planted situations
that only show up when sources are combined):

1. **Dashboards → Customer health** — pick a customer; panels query the CRM, warehouse,
   analytics, support and observability, one of them with Python across sources. Edit a panel
   or add one: the query editor previews results live.
2. **Agents → Daily customer health → Run now** — the agent writes a document with embedded
   panels and tracked findings (new / ongoing / resolved). A *Critical triage* agent is chained
   after it and starts automatically because there is a critical finding.
3. On the run, **select any sentence** and comment: ask a question, or correct the agent.
   Corrections make the agent propose a rule, fact or playbook change.
4. Mark the Everfield tracking-gap finding **not useful** with a reason. In **Review**, click
   **Run tests** on the proposed rule: the change is replayed against the saved test cases and
   flags that it breaks the two tests expecting that finding — which is the point. Accept it
   anyway (and update those tests), run the agent again: Everfield is now a known issue.
5. On a good run, **Save as test** — its recorded source data plus your expectations become a
   regression test for every future change.
6. **Agents → Configure** — instructions, skills (playbooks), sources, tool groups, triggers
   (cron, webhook, after another agent), output (findings, JSON schema), model, limits, and per
   kind of change whether the agent may apply it itself, only if its tests pass, or never.
7. **Sources → Permissions** — per tool: allow, ask (each call waits for approval), or block.

### Development

```bash
uv run open-checker serve --reload                # API on :8000
(cd frontend && npm run dev)                      # UI on :5173, proxies /api to :8000

make check                                        # ruff, ty, pytest, oxlint, tsc, vitest
```

CLI: `open-checker seed-demo`, `open-checker run <project-slug> <agent-slug> [--input TEXT]`.

## Building blocks

| Block | What it is | Where it lives |
| --- | --- | --- |
| **Source** | An MCP server (URL or stdio command), a REST API (endpoints declared as JSON) or a demo system. Per-tool policy: allow / ask / block. `${ENV_VAR}` placeholders keep secrets out of the database. | DB |
| **Query** | `{source, tool, args}`, `{code}` (Python in the sandbox, sources importable as modules) or `{ref}` to a saved query. Any JSON result becomes **data frames**. `${var}` interpolation. | inline, or `queries/*.yaml` |
| **Panel** | A query (or inline data) plus a visualization — `timeseries`, `bar`, `stat`, `table`, `status`, `text` — and options (unit, decimals, scale, fields, series_by, thresholds, highlight_from, …). | in dashboards and documents |
| **Dashboard** | Variables (from a query or a list) and panels on a grid. People and agents run them. | `dashboards/*.yaml` |
| **Agent** | Front matter (sources, skills, tools, model, triggers, output, limits, policy) and a markdown body: its instructions. | `agents/<slug>.md` |
| **Playbook** | How to do something. Agents load the ones listed as skills and can read the rest. | `playbooks/*.md` |
| **Rule** | A short binding instruction, optionally for some agents (`applies_to`) and with `expires`. | `rules/*.md` |
| **Fact** | What is true about your product, customers and systems. | any other `.md` |
| **Test case** | Input, a recorded snapshot of source data, and expectations (finding / no_finding / mentions / not_mentions / max_tool_calls / judge). | `evals/<agent>/*.yaml` |
| **Run** | One execution: a markdown **document** with embedded panels, optional **findings** (stable keys, tracked across runs) and optional **data** matching a JSON schema; a trace, usage and a snapshot of every source call. | DB |
| **Comment** | Question, correction or note on a run, a selected passage, a finding or a file. Questions and corrections are answered by the agent in a conversation. | DB |
| **Proposal** | An agent's change to a workspace file, validated before it is queued; with diff and test results. | DB |

Every workspace file is plain text on disk (`data/projects/<slug>/`), versioned on every change
(diff and undo in the UI), and validated before it is written.

## How agents work

* Built on **pydantic-ai**; the model is any pydantic-ai model id (`anthropic:claude-opus-5-5` by
  default when `ANTHROPIC_API_KEY` is set, `openai:…`, `google-gla:…`, local models, …),
  configurable per agent.
* **Behavior comes from files, capabilities from code.** The code only describes the tools; what
  an agent does, how it writes and what it must not do comes from its instructions, skills,
  rules and facts — all editable, all proposable by agents.
* **Tool groups**, enabled per agent: `sources` (call tools), `code` (Python in a
  [Monty](https://github.com/pydantic/monty) sandbox, no filesystem or network, sources as
  modules), `knowledge` (search, read, propose changes), `dashboards` (run dashboards and saved
  queries), `workspace` (past runs, feedback, test results — for reflection) and `agents` (hand
  work to another agent and use its output).
* **Triggers**: cron schedules (UTC), webhooks (`POST /api/hooks/<project>/<agent>?token=…`, the
  body becomes the input) and other agents (optionally only when they report a finding with a
  given label).
* **Control**: per agent and kind of file, a change is `suggest` (you review it),
  `auto_if_evals` (applied if no test case regresses) or `auto`. Source tools set to *ask* turn
  into approval requests.
* **Tests replay recorded data.** Every run records the source calls it made. A test case replays
  that snapshot with "today" pinned to its date, so the same input gives comparable results
  across versions of instructions, rules and knowledge. A proposed change is evaluated by running
  the affected cases with and without it.

## Configuration

Environment variables (or `.env`):

| Variable | Default | |
| --- | --- | --- |
| `OPEN_CHECKER_DATA_DIR` | `data` | SQLite database and workspaces |
| `OPEN_CHECKER_DEFAULT_MODEL` | derived | pydantic-ai model id; else `anthropic:claude-opus-5-5` if `ANTHROPIC_API_KEY`, `openai:gpt-5` if `OPENAI_API_KEY`, else `demo` |
| `OPEN_CHECKER_SCHEDULER_ENABLED` | `true` | in-process cron for agent schedules (UTC) |
| `OPEN_CHECKER_CODE_MODE_TIMEOUT_S` | `60` | per code execution |
| `OPEN_CHECKER_CORS_ORIGINS` | `["http://localhost:5173"]` | for the dev server |

## Project layout

```
src/open_checker/
  api/            FastAPI app and routes (projects, agents & runs, files, dashboards, evals, chat)
  connectors/     MCP, REST, demo and replay connectors behind one interface, with tool policies
  knowledge/      workspace file kinds and their validation (defs.py), the versioned store
  runtime/        agent factory, code-mode sandbox, queries, runs/chat/approvals, evals
  demo/           synthetic dataset, demo MCP servers, offline demo model, seed
  frames.py       data frames: any JSON → typed columns
  domain.py       what a run outputs (document with panels, findings, data)
  presets.py      editable starting files for new agents and projects
  models.py       persistence (SQLAlchemy)
  scheduler.py    cron scheduling
frontend/         React + TypeScript (Vite, Tailwind, TanStack Query)
tests/            backend tests (pytest) — frontend tests live next to components (vitest)
docs/             DESIGN-building-blocks.md, ARCHITECTURE.md, ASSUMPTIONS.md
```

See [docs/DESIGN-building-blocks.md](docs/DESIGN-building-blocks.md) for the why,
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the how and
[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) for the decisions to review.
