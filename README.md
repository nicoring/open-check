# open-checker

**Your daily checks, done by agents.** open-checker is a vendor-agnostic runtime for
context-aware autonomous agents that go through your tools — data warehouse, product analytics,
support desk, traces and observability, anything with an MCP server or a REST API — combine what
they see, and hand you a short **briefing** of what actually needs attention.

It is the AI-driven version of a dashboard: instead of fixed charts you scan every morning, you
get a report written for someone with two minutes, with views picked for *today's* situation.
Drill-down is a conversation with the agent. Every flow learns over time through a shared,
human-reviewed markdown knowledge base.

```
 Sources (MCP / REST) ──► Flow agent (pydantic-ai) ──► Briefing (headline, insights, views)
        ▲                     │  code mode (Monty sandbox)        │
        │                     ▼                                    ▼
        └──────────── Knowledge base (markdown wiki) ◄── training · feedback · drill-down
                         (changes are reviewed by a human)
```

## Quick start

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js ≥ 22 (only to build the UI).

```bash
uv sync
(cd frontend && npm install && npm run build)    # builds the UI into frontend/dist

# optional: a real model (any pydantic-ai provider works, see "Models")
export ANTHROPIC_API_KEY=...

uv run open-checker serve                         # http://127.0.0.1:8000
```

Open the app and click **Load demo project**. Without an API key everything still works, using
an offline, deterministic demo model (see below), so you can explore the whole product.

A suggested tour of the demo:

1. **Flows → Daily customer health → Train** — the agent explores five sources and proposes
   baselines, customer profiles and a data-source guide.
2. **Knowledge → Review** — accept, edit or reject what it learned (diffs shown).
3. **Run now** — the briefing finds the four planted situations, each of which only shows up
   when sources are combined: a churn risk (usage ↓ + angry tickets + renewal in 24 days), an
   incident (error spike right after a deploy, already reported by the customer), a tracking
   gap (an event vanished while usage is flat), and an upsell signal.
4. **Ask about this** on an insight — drill down in a conversation; the agent pulls data from
   all sources in one sandboxed script.
5. Mark the tracking gap **not useful** with a note ("expected, they migrate their SDK"),
   accept the resulting knowledge proposal, and **Run now** again — the briefing now lists it
   as known/expected, and the insight shows as resolved.

### Development

```bash
uv run open-checker serve --reload                # API on :8000
(cd frontend && npm run dev)                      # UI on :5173, proxies /api to :8000

make check                                        # all linters, type checkers and tests
```

CLI: `open-checker seed-demo`, `open-checker run <flow_id> [--training]`.

## Concepts

| Concept | What it is |
| --- | --- |
| **Project** | A product / team context. Owns sources, flows and one knowledge base. |
| **Source** (connector) | An MCP server (streamable HTTP URL or stdio command), a REST API (declare endpoints as JSON), or a built-in demo system. Agents see each source as a module of functions. `${ENV_VAR}` placeholders in configs keep secrets out of the database. |
| **Flow** | A recurring check: a brief ("what should the agent check?"), an audience, a set of sources, a cron schedule and optionally a model. |
| **Run** | One execution of a flow. *Check* runs produce a briefing; *training* runs produce knowledge. Every run has a trace (each data call, code execution and knowledge lookup with timings), token usage and status. |
| **Briefing** (report) | Headline, overall health, TL;DR, prioritized **insights** (with evidence, recommended action, confidence), 1–4 supporting views chosen by the agent (KPI tiles, entity health grid, time series, tables, markdown) and what was checked and fine. |
| **Insight** | Has a stable `key` across runs, so it is tracked as *new*, *ongoing (since …)* or *resolved*. You can rate it and add context. |
| **Knowledge base** | Markdown pages on disk (`data/wikis/<project>/`), shared by all flows of a project and included in every agent's context. Agents propose changes; you review them (or enable auto-apply). Every change is a revision you can diff and undo. |
| **Ask** (drill-down) | Conversations with the analyst, optionally anchored on a briefing / insight. It can query all sources and propose knowledge (`remember`). |

## How agents work

* Built on **pydantic-ai**; the model is any pydantic-ai model id (`anthropic:claude-opus-5-5`
  by default when `ANTHROPIC_API_KEY` is set, `openai:gpt-5`, `google-gla:…`, local models, …),
  configurable per flow.
* **Code mode**: instead of one model round-trip per tool call, the agent writes a Python snippet
  that runs in [Monty](https://github.com/pydantic/monty) — a sandboxed interpreter in a separate
  worker process with no filesystem or network access. Every source is importable as a module
  (`import crm, warehouse`), so the agent can fan out with `asyncio.gather`, join and aggregate
  in code, and return only what matters. Direct `call_tool` remains available.
* Context given to every run: the flow brief and audience, the project description, the source
  catalogue, the knowledge base, the insights of the previous run (for continuity) and human
  feedback on earlier insights.
* Output is a typed `Report` / `TrainingResult` (validated by pydantic; the model retries on
  invalid output). Learnings in the output become knowledge proposals.

### The offline demo model

When no provider key is configured, the default model is `demo`: a deterministic stand-in that
goes through the *real* pipeline — it writes analysis code that runs in the Monty sandbox against
the demo MCP servers, reads the knowledge base and feedback from its instructions (that is how
the learning loop is visible offline), and returns a typed report. It only understands the demo
sources; with your own sources it tells you to configure a model.

## Configuration

Environment variables (or `.env`):

| Variable | Default | |
| --- | --- | --- |
| `OPEN_CHECKER_DATA_DIR` | `data` | SQLite database and wikis |
| `OPEN_CHECKER_DEFAULT_MODEL` | derived | pydantic-ai model id; else `anthropic:claude-opus-5-5` if `ANTHROPIC_API_KEY`, `openai:gpt-5` if `OPENAI_API_KEY`, else `demo` |
| `OPEN_CHECKER_SCHEDULER_ENABLED` | `true` | in-process cron for flow schedules (UTC) |
| `OPEN_CHECKER_CODE_MODE_TIMEOUT_S` | `60` | per code execution |
| `OPEN_CHECKER_CORS_ORIGINS` | `["http://localhost:5173"]` | for the dev server |

## Project layout

```
src/open_checker/
  api/            FastAPI app and routes
  connectors/     MCP, REST and demo connectors behind one interface
  knowledge/      markdown wiki, revisions, proposals
  runtime/        agent factory, code-mode sandbox, run / chat execution, tracing
  demo/           synthetic dataset, demo MCP servers, offline demo model, seed
  domain.py       Report / Insight / Block schemas (the agent's output contract)
  models.py       persistence (SQLAlchemy)
  scheduler.py    cron scheduling
frontend/         React + TypeScript (Vite, Tailwind, TanStack Query)
tests/            backend tests (pytest) — frontend tests live next to components (vitest)
docs/             ARCHITECTURE.md, ASSUMPTIONS.md
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for design notes and
[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) for the decisions made while building the MVP.
