"""Runtime configuration, read from environment variables (prefix ``OPEN_CHECKER_``)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

DEMO_MODEL = "demo"
"""Pseudo model id for the built-in, offline heuristic model (no LLM key required)."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPEN_CHECKER_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    """Where the SQLite database and the per-project workspaces live."""

    default_model: str | None = None
    """pydantic-ai model string, e.g. ``anthropic:claude-opus-5-5`` or ``openai:gpt-5``.

    When unset, it is derived from whichever provider key is present, falling back to the
    offline ``demo`` model.
    """

    scheduler_enabled: bool = True
    code_mode_timeout_s: float = 60.0
    max_tool_output_chars: int = 20_000
    cors_origins: list[str] = ["http://localhost:5173"]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "open_checker.db"

    @property
    def workspace_root(self) -> Path:
        return self.data_dir / "projects"

    def resolve_default_model(self) -> str:
        if self.default_model:
            return self.default_model
        if os.environ.get("ANTHROPIC_API_KEY"):
            return "anthropic:claude-opus-5-5"
        if os.environ.get("OPENAI_API_KEY"):
            return "openai:gpt-5"
        return DEMO_MODEL


@lru_cache
def get_settings() -> Settings:
    return Settings()
