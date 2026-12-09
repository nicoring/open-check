# Architecture

## Overview

```
┌──────────────────────────── React UI (frontend/) ─────────────────────────────┐
│ Home · Agents (output/runs/tests/configure) · Run (document, comments, trace) │
│ Dashboards (variables, panel & query editor) · Ask · Review · Workspace       │
│ Tests · Activity · Sources (tool permissions) · Settings                      │
└───────────────────────────────────┬───────────────────────────────────────────┘
                                    │ JSON over HTTP (/api), polling for live state
┌───────────────────────────────────▼───────────────────────────────────────────┐
│ FastAPI (api/): routes_projects · routes_agents · routes_files ·              │
│                 routes_dashboards · routes_evals · routes_chat                │
├───────────────────────────────────────────────────────────────────────────────┤
│ Runtime (runtime/runner.py)                    AgentScheduler (cron, UTC)      │
│   start_run → execute_run → _run_agent → _finish_run → _chain (triggers)      │
│   send_message · add_comment · request_approval · on_proposal (policy)        │
│   evals.start_eval (replay, current vs proposed)                              │
│        │                                                                       │
│        ├─ ConnectorSet (connectors/) ── MCP · HTTP · demo · ReplayConnector    │
│        │     tool policies (allow/ask/block), records every call               │
│        ├─ QueryContext (runtime/queries.py) ── queries → frames, dashboards    │
│        ├─ CodeSandbox (runtime/codemode.py) ── Monty, sources as modules       │
│        ├─ Store (knowledge/store.py) ── workspace files, revisions, proposals  │
│        └─ pydantic-ai Agent (runtime/agent.py) ── tool groups, output model    │
├───────────────────────────────────────────────────────────────────────────────┤
│ SQLite (models.py): projects, connectors, runs, run_events, snapshots,        │
│ findings, comments, conversations, chat_messages, proposals, revisions,       │
│ eval_runs, action_requests                                                    │
│ Files: data/projects/<slug>/{agents,playbooks,rules,dashboards,queries,evals}/ │
└───────────────────────────────────────────────────────────────────────────────┘
```

## Files are the definitions, the database is the history

Everything that defines *behavior* is a text file in the project's workspace, with its kind
given by the folder (`knowledge/defs.py`): agents, playbooks, rules, facts, dashboards, saved
queries and test cases. Everything that *happened* is in SQLite: runs, events, findings,
comments, conversations, snapshots, proposals, revisions, eval runs and approvals.

`Store` is the only writer of files. Every write validates the file for its kind (an agent
must parse, a dashboard's panels must be valid, a rule needs a body, …) and records a
`Revision` (before / after, author, reason, proposal). Agents never write directly; they
`propose_change`, the proposal is applied to a copy and validated before it is queued, and
`Runtime.on_proposal` applies the proposing agent's policy for that kind of file. An agent can
only auto-apply changes to its *own* definition file, never to another agent's.

`Store.with_overrides` gives a read-only view of the workspace with some files replaced. Evals
use it to run "the proposed version" without touching disk.

## A run, step by step

1. A trigger (UI, cron, webhook, another agent's run, or an eval) calls `start_run`, which
   creates a `Run` (`queued`) and schedules `execute_run` on the runtime's event loop.
2. `_run_agent` loads the agent definition, opens its sources as a `ConnectorSet` (or, for a
   replayed eval, wraps them in `ReplayConnector`s), a `QueryContext` and a `CodeSandbox`
   (sources and `dashboards` as importable modules).
3. `build_instructions` assembles: the mechanics (what the tools do — code, not behavior), the
   date, the project, active rules, the agent's instructions, its skills, an index of other
   playbooks, the source catalogue and code-mode API, the dashboards, facts, and the run
   context (input, previous findings with feedback, recent comments).
4. The pydantic-ai agent runs with an output model derived from the agent's `output` spec: a
   markdown `document` with ```panel YAML blocks, plus `findings` and/or `data` if enabled. An
   output validator checks the panels and the schema and sends problems back to the model.
5. Each tool call, code execution, knowledge lookup, dashboard run and hand-over is recorded as
   a `RunEvent` as it happens (the UI polls them).
6. `_finish_run` resolves the document's panels (runs their queries, stores the frames on the
   run), records findings against the previous run of the same agent (new / ongoing /
   resolved), stores a `Snapshot` of the source calls, and `_chain` starts agents whose
   `agent` trigger matches (depth-limited).

## Queries, frames, panels

`frames.to_frames` turns any JSON result into frames: typed columns (`time`, `number`,
`string`, `boolean`, `other`). Records, objects of lists, objects that wrap lists of records,
single objects and scalars all have a defined shape, so a visualization never needs to know
which source produced the data. A query is a source tool call, sandboxed Python, or a
reference to a saved query; `${var}` is interpolated (a whole-string reference keeps the
variable's type). Visualizations are rendered client-side from frames
(`frontend/src/frames.ts`, `components/panels.tsx`).

## Code mode

`CodeSandbox` exposes each source as an `ExternalModule` of async host functions. Code runs in
a Monty worker subprocess; a host call suspends the sandbox, the runtime performs the real call
(through the same `ConnectorSet`, so policies apply and calls are recorded), and resumes. One
snippet runs at a time per session, so parallel tool calls from the model queue up. A tool set
to *ask* raises inside the sandbox after creating an approval request, and the model is told so.

## Evals

A test case names an agent (its folder), an input, a snapshot and expectations. `start_eval`
runs each case as a `Run` with `trigger="eval"` and `dry_run` (no proposals, approvals or
child runs are written), replaying the snapshot with "today" pinned to its date. `grade`
checks the expectations deterministically; `judge` expectations use a model and are skipped
with the demo model. For a proposal, the affected cases run twice — with the current workspace
and with the change overlaid — and the summary lists regressions and improvements. With an
`auto_if_evals` policy, the proposal is accepted only if cases cover it and none regresses.

## Feedback

```
comment (question) ──────────► conversation with the agent ──► answer
comment (correction) ────────► conversation ──► propose_change (rule / fact / playbook) ─┐
finding: not useful + reason ─► correction comment ───────────────────────────────────────┤
agent run / reflection agent ─► propose_change ────────────────────────────────────────────┤
                                                                                           ▼
                         policy: suggest → Review · auto_if_evals → test replay · auto → applied
```

Feedback and comments also reach the next run directly through its context, so they have an
effect before anything is reviewed.

## Extending

* **New source type**: implement `connectors.base.Connector` (`list_tools`, `call`, optional
  async context) and register it in `connectors/registry.py`.
* **New visualization**: add the name to `Viz` in `knowledge/defs.py` and a renderer in
  `frontend/src/components/panels.tsx`. Agents learn about it from the panel schema.
* **New tool group**: add tools to `runtime/agent.py`'s `TOOL_GROUPS` and a line to `MECHANICS`.
* **Notifications**: subscribe to run completion in `Runtime._finish_run`, or make a webhook
  source a tool that agents call (set it to *ask* to approve each message).

## Quality gates

`make check` runs ruff (lint and format), ty, pytest (workspace, connectors, code mode, the API
end to end, and the LLM path with scripted `FunctionModel`s), oxlint, `tsc -b` and vitest.
