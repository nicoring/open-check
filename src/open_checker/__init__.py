"""open-checker: a vendor-agnostic runtime for context-aware autonomous check agents."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os


def main() -> None:
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    parser = argparse.ArgumentParser(prog="open-checker")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="Run the API server (and the built UI, if present)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")
    sub.add_parser("seed-demo", help="Create the demo project")
    run = sub.add_parser("run", help="Run an agent now and print its output")
    run.add_argument("project", help="Project slug, e.g. acme-saas")
    run.add_argument("agent", help="Agent slug, e.g. daily-customer-health")
    run.add_argument("--input", default="", help="Input for the run")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run(
            "open_checker.api.app:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            reload=args.reload,
        )
    elif args.cmd == "seed-demo":
        from .config import get_settings
        from .db import Database
        from .demo.seed import seed_demo

        settings = get_settings()
        db = Database(settings.db_path)
        db.create_all()
        with db.session() as s:
            p = seed_demo(s, settings.workspace_root)
            print(f"Demo project '{p.name}' ready (id {p.id}).")
    elif args.cmd == "run":
        asyncio.run(_run_once(args.project, args.agent, args.input))


async def _run_once(project_slug: str, agent: str, input: str) -> None:
    from sqlalchemy import select

    from .config import get_settings
    from .db import Database
    from .models import Finding, Project, Run
    from .runtime.runner import Runtime

    settings = get_settings()
    db = Database(settings.db_path)
    db.create_all()
    with db.session() as s:
        project = s.scalars(select(Project).where(Project.slug == project_slug)).first()
        if project is None:
            raise SystemExit(f"No project {project_slug!r}")
        pid = project.id
    rt = Runtime(db, settings)
    await rt.start()
    try:
        run_id = rt.start_run(pid, agent, input=input)
        await rt.wait_idle()
        with db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            print(f"Run #{run.id}: {run.status}")
            if run.error:
                print(run.error)
            if run.document:
                print("\n" + run.document)
            for f in s.scalars(select(Finding).where(Finding.run_id == run_id).order_by(Finding.position)):
                print(f"  [{f.state}] {', '.join(f.labels)} — {f.title}")
    finally:
        await rt.stop()
