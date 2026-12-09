"""Model providers configured in the app: API keys, base URLs and the default model.

A model id is ``<provider>:<model name>``, e.g. ``anthropic:claude-opus-5-5`` or
``ollama:llama3.3``. When ``<provider>`` is a provider configured in the app, the model is built
with that provider's key and base URL. Otherwise the id goes to pydantic-ai unchanged, which
reads keys from the environment (``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``, …).

Keys are stored in the local SQLite database in plain text (single-user app, like source
configs). The API never returns them, only a hint of the last characters.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_ai import Agent
from pydantic_ai.models import Model

from .config import DEMO_MODEL, Settings
from .db import Database
from .models import AppSetting

ProviderKind = Literal["anthropic", "openai", "openrouter", "openai_compatible"]


@dataclass(frozen=True)
class KindInfo:
    label: str
    needs_key: bool
    needs_base_url: bool
    suggestions: tuple[str, ...]
    key_url: str = ""
    starter: str = ""
    """The model used when this provider is added and no default is chosen: the smallest one."""


KINDS: dict[str, KindInfo] = {
    "anthropic": KindInfo(
        "Anthropic",
        True,
        False,
        ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
        "https://console.anthropic.com/settings/keys",
        starter="claude-haiku-5-5",
    ),
    "openai": KindInfo(
        "OpenAI",
        True,
        False,
        ("gpt-5-mini", "gpt-5"),
        "https://platform.openai.com/api-keys",
        starter="gpt-5-mini",
    ),
    "openrouter": KindInfo(
        "OpenRouter",
        True,
        False,
        ("anthropic/claude-haiku-5-5", "anthropic/claude-opus-5-5", "openai/gpt-5"),
        "https://openrouter.ai/keys",
    ),
    "openai_compatible": KindInfo("OpenAI-compatible (Ollama, vLLM, LM Studio, …)", False, True, ()),
}

_ID = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")


class ProviderConfig(BaseModel):
    id: str
    """Prefix of model ids, e.g. ``anthropic`` or ``ollama``."""
    kind: ProviderKind
    api_key: str = ""
    base_url: str | None = None

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID.match(v):
            raise ValueError("Use lowercase letters, digits, - and _, starting with a letter")
        return v


class LLMConfig(BaseModel):
    providers: list[ProviderConfig] = Field(default_factory=list)
    default_model: str | None = None


def key_hint(key: str) -> str:
    return f"…{key[-4:]}" if len(key) >= 8 else ("set" if key else "")


class ModelRegistry:
    """Reads the provider configuration from the database and builds pydantic-ai models."""

    KEY = "llm"

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # ------------------------------------------------------------------ configuration

    def config(self) -> LLMConfig:
        with self.db.session() as s:
            row = s.get(AppSetting, self.KEY)
            return LLMConfig.model_validate(row.value) if row and row.value else LLMConfig()

    def save(self, cfg: LLMConfig) -> None:
        with self.db.session() as s:
            row = s.get(AppSetting, self.KEY)
            data = cfg.model_dump(mode="json")
            if row is None:
                s.add(AppSetting(key=self.KEY, value=data))
            else:
                row.value = data

    def provider(self, provider_id: str) -> ProviderConfig | None:
        return next((p for p in self.config().providers if p.id == provider_id), None)

    def default_model(self) -> str:
        """The configured default; else the first configured provider's first model; else the env."""
        cfg = self.config()
        if cfg.default_model:
            return cfg.default_model
        if self.settings.default_model:
            return self.settings.default_model
        for p in cfg.providers:
            info = KINDS[p.kind]
            if info.starter or info.suggestions:
                return f"{p.id}:{info.starter or info.suggestions[0]}"
        return self.settings.resolve_default_model()

    def suggestions(self) -> list[str]:
        out = [f"{p.id}:{m}" for p in self.config().providers for m in KINDS[p.kind].suggestions]
        return [*out, DEMO_MODEL]

    # ------------------------------------------------------------------ models

    def build(self, model_id: str) -> Model | str:
        """A pydantic-ai model for ``model_id`` (a plain string when no in-app provider matches)."""
        prefix, _, name = model_id.partition(":")
        p = self.provider(prefix) if name else None
        if p is None:
            return model_id
        return build_model(p, name)

    async def list_models(self, provider_id: str) -> list[str]:
        p = self.provider(provider_id)
        if p is None:
            raise KeyError(f"No provider {provider_id!r}")
        client: Any = _provider(p).client
        page = await asyncio.wait_for(client.models.list(), timeout=20)
        ids = [m.id async for m in page] if hasattr(page, "__aiter__") else [m.id for m in page.data]
        return sorted(ids)

    async def test(self, model_id: str) -> tuple[bool, str, int]:
        """Send a tiny prompt. Returns (ok, answer or error, milliseconds)."""
        start = time.perf_counter()
        try:
            agent: Agent[None, str] = Agent(self.build(model_id))
            res = await asyncio.wait_for(agent.run("Reply with the single word: ready"), timeout=60)
            ok, msg = True, res.output.strip()[:200]
        except Exception as e:
            ok, msg = False, f"{type(e).__name__}: {e}"[:500]
        return ok, msg, round((time.perf_counter() - start) * 1000)


def _provider(p: ProviderConfig) -> Any:
    if p.kind == "anthropic":
        from pydantic_ai.providers.anthropic import AnthropicProvider

        return AnthropicProvider(api_key=p.api_key or None, base_url=p.base_url or None)
    if p.kind == "openrouter":
        from pydantic_ai.providers.openrouter import OpenRouterProvider

        return OpenRouterProvider(api_key=p.api_key or None)
    from pydantic_ai.providers.openai import OpenAIProvider

    if p.kind == "openai_compatible":
        # local servers usually ignore the key, but the client insists on one
        return OpenAIProvider(base_url=p.base_url, api_key=p.api_key or "not-needed")
    return OpenAIProvider(api_key=p.api_key or None, base_url=p.base_url or None)


def build_model(p: ProviderConfig, name: str) -> Model:
    if p.kind == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel

        return AnthropicModel(name, provider=_provider(p))
    if p.kind == "openai":
        from pydantic_ai.models.openai import OpenAIResponsesModel

        return OpenAIResponsesModel(name, provider=_provider(p))
    from pydantic_ai.models.openai import OpenAIChatModel

    return OpenAIChatModel(name, provider=_provider(p))
