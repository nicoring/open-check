"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from ..config import Settings, get_settings
from ..db import Database
from ..runtime.runner import Runtime
from ..scheduler import AgentScheduler
from . import (
    routes_agents,
    routes_chat,
    routes_dashboards,
    routes_evals,
    routes_files,
    routes_llm,
    routes_projects,
)
from .state import AppState

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def create_app(settings: Settings | None = None, *, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    database = db or Database(settings.db_path)
    database.create_all()
    runtime = Runtime(database, settings)
    scheduler = AgentScheduler(database, runtime, enabled=settings.scheduler_enabled)
    runtime.on_agents_changed = scheduler.sync_project

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        await runtime.start()
        scheduler.start()
        log.info("open-checker ready (default model: %s)", runtime.models.default_model())
        try:
            yield
        finally:
            scheduler.shutdown()
            await runtime.stop()

    app = FastAPI(title="open-checker", version="0.2.0", lifespan=lifespan)
    app.state.oc = AppState(settings=settings, db=database, runtime=runtime, scheduler=scheduler)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for r in (
        routes_projects,
        routes_agents,
        routes_files,
        routes_dashboards,
        routes_evals,
        routes_chat,
        routes_llm,
    ):
        app.include_router(r.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if STATIC_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str, request: Request) -> Response:
            if full_path.startswith("api/"):
                raise HTTPException(404)
            candidate = (STATIC_DIR / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(STATIC_DIR):
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html")

    return app
