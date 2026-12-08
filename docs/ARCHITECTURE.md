# Architecture

## Overview

```
┌────────────────────── React UI (frontend/) ──────────────────────┐
│ Briefing · Flows (report/history/train/settings) · Ask · Knowledge │
│ (review queue, history) · Runs (monitor) · Sources                 │
└──────────────────────────────┬────────────────────────────────────┘
                               │ JSON over HTTP (/api), polling for live state
┌──────────────────────────────▼────────────────────────────────────┐
│ FastAPI (api/)                                                     │
│   routes_projects · routes_flows · routes_wiki · routes_chat       │
├────────────────────────────────────────────────────────────────────┤
│ Runtime (runtime/runner.py)        FlowScheduler (APScheduler cron) │
│   start_run / execute_run           → runtime.start_run(...)        │
│   send_message / _answer                                            │
│        │                                                            │
│        ├─ ConnectorSet  ── MCPConnector ── MCP server (URL / stdio)  │
│        │   (connectors/)  └ HTTPConnector ─ REST API                │
│        │                  └ demo ─ in-process FastMCP servers       │
│        ├─ CodeSandbox (Monty pool, one session per run)             │
│        ├─ Wiki (knowledge/) ─ markdown files + revisions/proposals  │
│        └─ pydantic-ai Agent (runtime/agent.py)                      │
│             tools: run_code · call_tool · wiki_search · wiki_read · │
│                    remember (chat)                                  │
│             output: Report | TrainingResult | str (chat)            │
├────────────────────────────────────────────────────────────────────┤
│ SQLite (models.py): projects, connectors, flows, runs, run_events, │
│ insights, conversations, chat_messages, wiki_proposals,            │
│ wiki_revisions                                                     │
└────────────────────────────────────────────────────────────────────┘
```

## A check run, step by step

1. `POST /api/flows/{id}/runs` (or the cron trigger) creates a `Run` row (`queued`) and
   schedules `execute_run` on the runtime's event loop (thread-safe, since sync FastAPI
   handlers run in a worker thread).
2. The flow's enabled connectors are opened as a `ConnectorSet`. Failures are recorded, not
   fatal. Tool catalogues are listed once.
3. Instructions are assembled (`build_instructions`): role for the mode, date, project and flow
   brief, audience, run guidance, the source catalogue, the code-mode API (rendered as Python
   signatures), the knowledge base, previous open insights and human feedback, and the report
   writing guide.
4. The pydantic-ai agent runs with `output_type=Report`. Every tool call, code execution and
   knowledge lookup goes through a `Recorder` that persists `RunEvent`s immediately, so the UI
   can show live progress.
5. On success: learnings → `WikiProposal`s; the report is stored; insights are diffed against
   the previous successful run of the flow → `InsightRecord`s with state new / ongoing /
   resolved (resolved ones are copied forward so the UI can show what went away).

## Code mode

`CodeSandbox` exposes each connector as an `ExternalModule` whose attributes are async host
functions. Code runs in a Monty worker subprocess; the host function call suspends the
sandbox, the runtime performs the real call (MCP / HTTP), records it, and resumes. Variables
persist within a run. Timeouts or crashes discard the session; the next call gets a fresh one.

Why: a check across N customers × M systems would otherwise need N×M model round-trips, each
dumping raw rows into context. In code mode the model writes one fan-out + aggregation script
and sees a compact result — faster, cheaper, and more reliable at combining sources.

## Learning loop

```
training run ─┐
run learnings ─┼─► WikiProposal (pending) ──review──► wiki page (markdown) ──► next run's context
feedback note ─┤                     └─ auto-apply (opt-in)
chat remember ─┘
feedback verdict + note ───────────────────────────────────────────────────► next run's context
```

Everything the agent writes is reviewable and reversible (`WikiRevision` with before/after).

## Extending

* **New source type**: implement `connectors.base.Connector` (`list_tools`, `call`, optional
  async context) and register it in `connectors/registry.py`.
* **New view type**: add a block model to `domain.py` (the `Block` union) and a renderer in
  `frontend/src/components/blocks.tsx`. The agent picks it up automatically through the
  output schema.
* **Notifications**: subscribe to run completion in `Runtime._finish_run` and post the headline
  + TL;DR + link.

## Quality gates

`make check` runs: ruff (lint + format check), ty (Astral type checker), pytest (unit + API end-to-end
learning loop + scripted-LLM path), oxlint, `tsc -b` (strict), vitest.
