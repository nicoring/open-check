# Assumptions & decisions (for review)

This MVP was built in a hands-off session. Every place where I had to make a call is listed
here, roughly in order of how much it shapes the product. Items marked **⚑** are the ones I'd
most like you to confirm or overrule.

## Product

1. **⚑ The unit of output is a "briefing", not a dashboard.** A run produces a typed `Report`:
   headline → health → TL;DR → prioritized insights (evidence, recommended action, confidence)
   → 1–4 supporting views the agent picks (KPI tiles, entity health grid, time series, table,
   markdown) → "checked and fine". The agent chooses views from a fixed set of block types
   rather than generating arbitrary UI — safer to render, consistent look, still situational.
2. **⚑ "Drill-down" = a conversation anchored on the briefing / insight**, opened in a side
   drawer. The agent gets the briefing as context, can query every source, and can propose
   knowledge (`remember`). Conversations are kept and can be opened as full pages under *Ask*.
3. **Insight continuity via stable keys.** The model is asked to reuse keys like
   `copperleaf:churn-risk`; the runtime marks insights *new / ongoing (since …) / resolved*
   against the previous successful run of the same flow. If a model is sloppy with keys,
   continuity degrades (no fuzzy matching yet).
4. **Project briefing** aggregates the latest run of every flow; the same key reported by
   several flows is shown once (most severe).
5. **"Train"** is interpreted as an exploration run whose output is knowledge (baselines,
   entity profiles, how sources connect, open questions), not a report. Other learning
   channels: feedback notes on insights, `remember` in conversations, and direct wiki edits.
   There is no model fine-tuning; "improves over time" = better context.
6. **Feedback** is 👍 / 👎 plus an optional note. A note becomes a knowledge proposal (page
   `feedback/<entity>.md`) that mentions the insight key, and is also passed to future runs of
   the flow directly as "human feedback on earlier insights" — so it has effect even before the
   proposal is reviewed.
7. **Users/auth/multi-tenancy are out of scope.** Single-user, local tool. No login. Anyone
   who can reach the port can do everything — run it on localhost or behind your own auth proxy.
8. **Notifications (Slack / email) are not included.** The briefing lives in the UI. This is the
   most obvious next step for an "exec gets the report" workflow.

## Knowledge base

9. **⚑ Agent-written knowledge is reviewed by default.** Proposals wait in *Knowledge → Review*
   (diff, edit-before-accept, reject). A per-project toggle enables auto-apply; every change —
   human or agent — is a revision that can be diffed and undone.
10. **Pages are markdown files on disk** (`data/wikis/<project-slug>/…`), so they can be read,
    grepped or put in git outside the app. The revision log lives in SQLite. If you edit files
    on disk directly, the app sees the change but has no revision for it.
11. **Agent proposals append** a note to a page (creating it if needed). Agents cannot rewrite or
    delete pages; only humans can. Keeps reviews small and the failure mode benign.
12. **The whole wiki is put into the agent's context** while it is under ~24k characters;
    beyond that the agent gets an index and uses `wiki_search` / `wiki_read`. Search is naive
    keyword scoring — no embeddings yet.

## Runtime

13. **⚑ Default model `anthropic:claude-opus-5-5`** when `ANTHROPIC_API_KEY` is set (then
    `openai:gpt-5` for `OPENAI_API_KEY`), overridable globally (`OPEN_CHECKER_DEFAULT_MODEL`) and
    per flow. Any pydantic-ai model id works — that is the "vendor-agnostic" part for models.
    No real-provider run was executed during development (no key on the build machine); the
    LLM path is covered by tests with a scripted `FunctionModel` exercising the same tools,
    instructions and output schema.
14. **⚑ Offline demo model.** Without a key the default is `demo`, a deterministic stand-in that
    runs the real pipeline (code mode, MCP sources, knowledge, typed output) but only
    understands the demo dataset. It is clearly flagged in the UI.
15. **Code mode is on by default** and implemented with Monty (`pydantic-monty`): one sandbox
    session per run (variables persist between `run_code` calls), sources exposed as importable
    modules of async functions, keyword-only args, 60 s per execution, 512 MB, ≤ 400 tool calls
    per execution. Direct `call_tool` is always available too. Monty is a Python subset; if a
    model writes unsupported Python it gets the error and retries.
16. **Limits per run**: 40 model requests, 120 tool calls, 15 minutes. Not configurable in the
    UI yet.
17. **One broken source does not fail a run.** It is reported in the trace and to the agent as
    unavailable, so the briefing can mention the data gap.
18. **Execution is in-process** (asyncio tasks + APScheduler cron, UTC). Runs that were in flight
    when the server stopped are marked failed on restart. A flow cannot have two runs at once.
    No queue/worker separation — fine for a single node, the first thing to change for scale.
19. **SQLite** via SQLAlchemy, tables created on startup. **No migrations** (Alembic) yet — schema
    changes during the MVP phase mean deleting `data/open_checker.db`.
20. **Secrets**: connector configs are stored in plain text in SQLite; use `${ENV_VAR}`
    placeholders to keep tokens in the environment. MCP stdio commands run on the server with
    the server's permissions — only configure commands you trust.

## Connectors

21. **MCP first** (streamable HTTP URL with headers, or stdio command) plus a **generic REST
    connector** where you declare endpoints as JSON. No OAuth flows, no OpenAPI import yet.
22. **The demo** is a fictional B2B SaaS ("Acme SaaS") with six customers and five systems (CRM,
    warehouse, product analytics, support/feedback, observability). Each system is a real
    FastMCP server running in-process, so the demo goes through the same MCP client path as a
    remote server. Data is generated deterministically relative to "today".

## UI

23. React + TypeScript + Vite, Tailwind, TanStack Query; no component library. Live progress via
    polling (1–2 s while something runs) rather than SSE/websockets — simpler, robust, good
    enough for runs that take seconds to minutes.
24. Status colors follow a validated status palette and are always paired with an icon and a
    text label (never color alone). Charts are hand-rolled SVG with hover tooltips and a
    "show data" table fallback. Light theme only for now.
25. The built UI is served by the Python server from `frontend/dist`, so production is a single
    process. During development Vite proxies `/api`.

## Environment notes

26. Node.js was not installed on the build machine; I installed the Node LTS tarball into
    `~/.local/node` (no system changes, not added to your shell profile). Add
    `~/.local/node/bin` to your `PATH`, or use your own Node ≥ 22.
27. Nothing was committed to git — the working tree is left for you to review.
