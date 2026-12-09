# Assumptions & decisions (for review)

Every place where I had to make a call while building the building-blocks redesign is listed
here, roughly in order of how much it shapes the product. Items marked **⚑** are the ones I'd
most like you to confirm or overrule. (The MVP's assumptions are in git history.)

## The model of the product

1. **⚑ Files are the source of truth for behavior.** Agents, playbooks, rules, facts,
   dashboards, saved queries and test cases are text files under `data/projects/<slug>/`, kind by
   folder. You can read, grep or put them in git outside the app. The app versions every change
   it makes; edits made directly on disk are picked up but have no revision.
2. **⚑ An agent is one markdown file**: YAML front matter for settings, the body is its
   instructions. Presets (check, explore, analyst, triage, reflection, blank) only fill in the
   starting file — there is no "mode" in code any more. The code describes what tools *do*
   (`MECHANICS`); what an agent should *do* is always in files.
3. **⚑ Output is a markdown document with embedded panels**, plus optional findings and optional
   schema-checked data. Findings are opt-in per agent. Labels on findings are free text; only the
   words critical / high / medium / low / info get severity styling and ordering.
4. **Dashboards follow Grafana's model** (variables, panels, a query + a visualization, data
   frames) but deliberately small: six visualizations, a six-column grid with three widths, no
   time-range picker (tools take their own `days` arguments), no alerting. Charts follow a
   validated categorical palette with at most 8 series; extra series are listed as "+N more".
5. **Comment anywhere**: on a run, any selected passage of its document, a finding or a file.
   *Question* → the agent answers in a conversation; *correction* → it answers and proposes a
   change; *note* → kept and shown to the next run. Comments on dashboard panels and individual
   trace steps are not in the UI yet (the API accepts `event` targets).

## Control and evolution

6. **⚑ Per-agent autonomy per kind of file** — `suggest` (default for everything), `auto_if_evals`,
   `auto`. An agent can only auto-apply changes to its *own* definition, never another agent's.
   With `auto_if_evals`, a change is applied only when test cases cover it and none regresses;
   otherwise it waits in Review with the reason.
7. **⚑ Tool policies per source tool** — `allow` / `ask` / `block`. *Ask* creates an approval
   request and the agent is told the call is pending; approving it executes the call later, but
   the result is not fed back into the run that asked (it is shown on the request). Blocked tools
   are invisible to agents.
8. **Proposals are validated before they are queued** (a broken agent file or dashboard can't be
   proposed). YAML files are always replaced as a whole; markdown can be appended to.
9. **Chained agents** run after another agent's successful run, optionally only when it reported
   a finding with a given label. The chain is limited to depth 3; agents can also call each other
   explicitly with the `agents` tool group (same limit).
10. **Webhooks** use one token per project in the URL (`?token=`). Anyone with the token can start
    the project's webhook-enabled agents. The body (up to 50,000 characters) becomes the run's input.

## Tests (evals)

11. **⚑ Test cases replay recorded source data.** Every run that called a source stores a snapshot
    of those calls. Replay matches calls by tool and arguments; a call that wasn't recorded fails
    with a clear error, and the run notes the miss. With a real model that explores differently
    from the recorded run, misses are likely — the fix is to save cases from runs of the same
    agent, or to record broader snapshots. "Today" is pinned to the snapshot's date.
12. **Expectations are deliberately simple** — finding / no_finding (substring of key, title or
    entity), mentions / not_mentions (document text), max_tool_calls, judge (a model answers yes/no
    with a reason). The judge is skipped with the demo model; a case with only skipped checks is
    reported as *skipped*, not failed.
13. **Eval runs are dry runs**: no proposals, approvals or child runs are written. They show up as
    runs with trigger `eval`, hidden from lists unless asked for.
14. **Schema output is checked shallowly** — the JSON schema is given to the model, and the runtime
    only checks required top-level keys. Full JSON-schema validation is a small step if needed.

## Runtime

15. **⚑ Default model `anthropic:claude-opus-5-5`** when `ANTHROPIC_API_KEY` is set (then
    `openai:gpt-5` for `OPENAI_API_KEY`), overridable globally and per agent. No real-provider run
    was executed during development; the LLM path is covered by tests with scripted
    `FunctionModel`s exercising the same tools, instructions, output validation and retries.
16. **Offline demo model** (`demo`) is a test fixture that goes through the real pipeline but only
    understands the demo dataset. It is flagged in the UI. With real access, the demo should
    become recorded sources plus test cases.
17. **Limits per run** default to 40 model requests, 120 tool calls, 15 minutes, configurable per
    agent. Code mode: 60 s per execution, one snippet at a time per run.
18. **Execution is in-process** (asyncio + APScheduler cron in UTC; the scheduler re-reads agent
    files every 5 minutes and after every change through the app). Runs in flight when the server
    stops are marked failed on restart. An agent can't run twice at once (HTTP 409).
19. **⚑ No migrations.** The schema changed completely from the MVP. Delete `data/open_checker.db`
    (and `data/wikis/`) from an MVP install; tables are created on startup.
20. **Secrets**: connector configs are stored in plain text in SQLite; use `${ENV_VAR}`
    placeholders. MCP stdio commands run with the server's permissions.
21. **Single user, no auth.** Anyone who can reach the port can do everything. Authors in the
    revision log are `user` or `agent:<slug>`.

## UI

22. React + TypeScript + Vite, Tailwind, TanStack Query; no component library. Live state by
    polling. Status is always icon + text, never color alone. Light theme only.
23. **Editing a dashboard in the UI rewrites its YAML** — key order is kept, but comments in the
    file are lost. Edit the file in Workspace if you keep comments there.
24. **Configure form vs raw file**: the agent form covers every front-matter field; the raw file
    is always one click away and is what is saved.
25. The navigation is organised by building block (Agents, Dashboards, Workspace, Tests, Sources)
    plus the two places you act (Home, Review). *Ask* talks to any agent; the default is the
    project's `analyst`.

## Environment notes

26. Node.js was installed into `~/.local/node` on the build machine (no system changes, not added
    to your shell profile); the Makefile adds it to `PATH`. Use your own Node ≥ 22 if you prefer.
27. Nothing from the redesign is committed yet — the working tree is left for you to review.
