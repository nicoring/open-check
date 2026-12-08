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
    run = sub.add_parser("run", help="Run one flow now and print the briefing")
    run.add_argument("flow_id", type=int)
    run.add_argument("--training", action="store_true")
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
            p = seed_demo(s, settings.wiki_root)
            print(f"Demo project '{p.name}' ready (id {p.id}).")
    elif args.cmd == "run":
        asyncio.run(_run_once(args.flow_id, "training" if args.training else "check"))


async def _run_once(flow_id: int, kind: str) -> None:
    from .config import get_settings
    from .db import Database
    from .models import Run
    from .runtime.runner import Runtime

    settings = get_settings()
    db = Database(settings.db_path)
    db.create_all()
    rt = Runtime(db, settings)
    await rt.start()
    try:
        run_id = rt.start_run(flow_id, kind=kind)
        await rt.wait_idle()
        with db.session() as s:
            run = s.get(Run, run_id)
            assert run is not None
            print(f"Run #{run.id}: {run.status}")
            if run.error:
                print(run.error)
            if run.report:
                print(f"\n{run.report['headline']}\n")
                for line in run.report["tldr"]:
                    print(f"  • {line}")
            if run.training:
                print(run.training["summary"])
    finally:
        await rt.stop()
