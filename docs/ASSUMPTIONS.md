# Assumptions & decisions (for review)

Every place where I had to make a call while building the building-blocks redesign is listed
here, roughly in order of how much it shapes the product. Items marked **⚑** are the ones I'd
most like you to confirm or overrule. (The MVP's assumptions are in git history.)

## The model of the product

1. **⚑ Files are the source of truth for behavior.** Agents, playbooks, rules, facts,
   dashboards, saved queries and test cases are text files under `data/projects/<slug>/`, kind by
   folder. You can read, grep or put them in git outside the app. The app versions every change
   it makes; edits made directly on disk are picked up but have no revision.
2. **⚑ An agent is one markdown file**: YAML front matter for settings; the body has a `## Goal`
   (what the person behind it cares about, human-owned), a `## Approach` (numbered steps the agent
   learns and improves) and optional notes. Files without these sections still work (the whole
   body is notes). Presets (customer success manager, check, explore, analyst, triage, blank)
   only fill in the starting file — there is no "mode" in code. The code describes what tools *do*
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

6. **⚑ Per-agent autonomy per kind of change** — `suggest` (the default), `auto_if_evals`, `auto`,
   for its approach, facts, rules, playbooks, its other settings, dashboards and tests. The task
   presets (customer success, check) start with `approach: auto_if_evals`: the approach evolves on
   its own as long as the agent's tests still pass. An agent can only auto-apply changes to its
   *own* definition, never another agent's. **Never automatic, whatever the policy:** changes to the
   goal, removing a file, and an agent widening its own policy. With `auto_if_evals`, a change is
   applied only when test cases cover it and none regresses; otherwise it waits in Review with the
   reason.
7. **⚑ Tool policies per source tool** — `allow` / `ask` / `block`. *Ask* in a run **pauses the run**
   (state in the DB, survives restarts); when every request of the pause is decided, the run
   continues and the agent gets the result or "rejected" with your note. There is no timeout: a
   waiting run waits until someone decides (rejecting is how you cancel it). In conversations the
   call is queued and executes on approval, without feeding back into the conversation. Blocked
   tools are invisible to agents.
7b. **⚑ Reflection ("dreaming") is per agent**, on demand or on a cron (`learning.reflect`; the task
   presets reflect Mondays 05:00 UTC). It sees a digest of what happened since its last
   reflection and may change its approach, propose facts and rules, and propose removing rules that
   only apply to it (folded into the approach). It has no source access while reflecting and
   writes no findings. The cross-agent "reflection" preset of the previous version is gone:
   every agent reflects on its own work. Usage limits apply per reflection like a run.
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
    stops are marked failed on restart; runs *waiting* for approval keep waiting (and resume on
    start if everything was already decided). An agent can't run twice at once (HTTP 409); a
    waiting run doesn't block a new one.
19. **⚑ No migrations, only additive columns.** On startup, missing tables are created and new
    columns that are nullable or have a default are added to existing tables (that's how the
    pause/resume fields arrive in an existing database). Anything else needs a fresh database:
    delete `data/open_checker.db` (and `data/wikis/` from an MVP install). Existing agent files
    keep working without `## Goal` / `## Approach`; reload the demo (delete `data/`, then
    `open-checker seed-demo`) to see the goal-based Customer success manager.
20. **Secrets**: connector configs and model provider keys (Models & keys) are stored in plain
    text in SQLite; the API never returns keys, only their last four characters. Use `${ENV_VAR}`
    placeholders in sources. MCP stdio commands run with the server's permissions. Models & keys
    is instance-wide (all projects), though it's reached from inside a project.
20b. **The setup assistant** (`builder`, built in, not a workspace file) saves sources directly —
    they are local configuration — but agents only as drafts you accept. Its `fetch_url` reads
    public http(s) addresses only (private, loopback and link-local addresses are refused), to read
    API docs or sample a response. It uses the default model; it has no file of its own to change.
20c. **Saved snippets** are saved queries (`queries/*.yaml`) whose query is code. Agents with code
    mode save working code with `save_snippet`, see the list in their instructions, and run one
    with `run_snippet`. The `snippets` policy defaults to *auto*: snippets are working memory, and
    a bad one is fixed by saving it again; set it to *suggest* to review them. A snippet used by a
    dashboard can be changed by an agent that way.
21. **Single user, no auth.** Anyone who can reach the port can do everything. Authors in the
    revision log are `user` or `agent:<slug>`.

## UI

22. React + TypeScript + Vite, Tailwind, TanStack Query; no component library. Live state by
    polling. Status is always icon + text, never color alone. Light theme only.
23. **Editing a dashboard in the UI rewrites its YAML** — key order is kept, but comments in the
    file are lost. Edit the file in Workspace if you keep comments there.
24. **Configure form vs raw file**: the agent form covers every front-matter field; the raw file
    is always one click away and is what is saved.
25. The navigation has three groups: **Results** (overview, review, activity, ask), **Agents**
    (build with AI, agents, sources, dashboards, tests) and **Knowledge** (the workspace files).
    *Build with AI* is the starting point; presets and the forms remain for exact control. *Ask*
    talks to any agent; the default is the project's `analyst`.

## Environment notes

26. Node.js was installed into `~/.local/node` on the build machine (no system changes, not added
    to your shell profile); the Makefile adds it to `PATH`. Use your own Node ≥ 22 if you prefer.
27. Each round of changes is committed on `main`; pushing is left to you (no SSH key on the
    build machine).
