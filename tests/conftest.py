from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from open_checker.api.app import create_app
from open_checker.config import Settings
from open_checker.db import Database
from open_checker.models import Project


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, default_model="demo", scheduler_enabled=False)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    # a file database like in production: the in-memory one is a single connection shared by threads
    database = Database(tmp_path / "test.db")
    database.create_all()
    return database


@pytest.fixture
def project(db: Database) -> Project:
    with db.session() as s:
        p = Project(slug="test", name="Test")
        s.add(p)
        s.flush()
        s.expunge(p)
    return p


@pytest.fixture
def client(settings: Settings, db: Database) -> Iterator[TestClient]:
    app = create_app(settings, db=db)
    with TestClient(app) as c:
        yield c


def wait_for(client: TestClient, url: str, done: Any, timeout: float = 60) -> dict[str, Any]:
    """Poll ``url`` until ``done(json)`` is true."""
    deadline = time.monotonic() + timeout
    while True:
        data: dict[str, Any] = client.get(url).json()
        if done(data):
            return data
        if time.monotonic() > deadline:
            raise TimeoutError(f"{url} did not finish: {data}")
        time.sleep(0.1)


def wait_run(client: TestClient, run_id: int, *, waiting: bool = False) -> dict[str, Any]:
    """Wait until the run finished (or, with ``waiting``, until it paused for approval)."""
    done = ("succeeded", "failed", "waiting") if waiting else ("succeeded", "failed")
    return wait_for(client, f"/api/runs/{run_id}", lambda d: d["status"] in done)


@pytest.fixture
async def monty_pool() -> AsyncIterator[Any]:
    from pydantic_monty import AsyncMonty

    async with AsyncMonty(request_timeout=30) as pool:
        yield pool
