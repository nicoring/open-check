"""Model providers, API keys and the default model (instance-wide, edited in the app)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from ..config import DEMO_MODEL
from ..llm import KINDS, LLMConfig, ProviderConfig, ProviderKind, key_hint
from .state import StateDep

router = APIRouter(prefix="/api/llm")


class ProviderOut(BaseModel):
    id: str
    kind: str
    label: str
    base_url: str | None
    has_key: bool
    key_hint: str


class KindOut(BaseModel):
    kind: str
    label: str
    needs_key: bool
    needs_base_url: bool
    suggestions: list[str]
    key_url: str


class LLMOut(BaseModel):
    providers: list[ProviderOut]
    default_model: str | None
    """What was chosen in the app (``None``: derived)."""
    effective_model: str
    demo_mode: bool
    kinds: list[KindOut]
    suggestions: list[str]


class ProviderIn(BaseModel):
    kind: ProviderKind
    api_key: str | None = None
    """``None`` keeps the stored key; ``""`` removes it."""
    base_url: str | None = None


class DefaultIn(BaseModel):
    model: str | None


class TestIn(BaseModel):
    model: str


class TestOut(BaseModel):
    ok: bool
    message: str
    ms: int


def _out(state: StateDep) -> LLMOut:
    reg = state.runtime.models
    cfg = reg.config()
    effective = reg.default_model()
    return LLMOut(
        providers=[
            ProviderOut(
                id=p.id,
                kind=p.kind,
                label=KINDS[p.kind].label,
                base_url=p.base_url,
                has_key=bool(p.api_key),
                key_hint=key_hint(p.api_key),
            )
            for p in cfg.providers
        ],
        default_model=cfg.default_model,
        effective_model=effective,
        demo_mode=effective == DEMO_MODEL,
        kinds=[
            KindOut(
                kind=k,
                label=v.label,
                needs_key=v.needs_key,
                needs_base_url=v.needs_base_url,
                suggestions=list(v.suggestions),
                key_url=v.key_url,
            )
            for k, v in KINDS.items()
        ],
        suggestions=reg.suggestions(),
    )


@router.get("", response_model=LLMOut)
def get_llm(state: StateDep) -> LLMOut:
    return _out(state)


@router.put("/providers/{provider_id}", response_model=LLMOut)
def put_provider(provider_id: str, body: ProviderIn, state: StateDep) -> LLMOut:
    reg = state.runtime.models
    cfg = reg.config()
    current = next((p for p in cfg.providers if p.id == provider_id), None)
    key = body.api_key if body.api_key is not None else (current.api_key if current else "")
    info = KINDS[body.kind]
    if info.needs_base_url and not body.base_url:
        raise HTTPException(422, "This provider needs a base URL, e.g. http://localhost:11434/v1 for Ollama")
    if info.needs_key and not key:
        raise HTTPException(422, f"{info.label} needs an API key")
    try:
        new = ProviderConfig(
            id=provider_id, kind=body.kind, api_key=key.strip(), base_url=body.base_url or None
        )
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"]) from e
    providers = [p for p in cfg.providers if p.id != provider_id] + [new]
    reg.save(LLMConfig(providers=providers, default_model=cfg.default_model))
    return _out(state)


@router.delete("/providers/{provider_id}", response_model=LLMOut)
def delete_provider(provider_id: str, state: StateDep) -> LLMOut:
    reg = state.runtime.models
    cfg = reg.config()
    default = cfg.default_model
    if default and default.split(":", 1)[0] == provider_id:
        default = None
    reg.save(LLMConfig(providers=[p for p in cfg.providers if p.id != provider_id], default_model=default))
    return _out(state)


@router.put("/default", response_model=LLMOut)
def put_default(body: DefaultIn, state: StateDep) -> LLMOut:
    reg = state.runtime.models
    cfg = reg.config()
    model = (body.model or "").strip() or None
    if model and model != DEMO_MODEL and ":" not in model:
        raise HTTPException(422, "Use <provider>:<model>, e.g. anthropic:claude-opus-5-5")
    reg.save(LLMConfig(providers=cfg.providers, default_model=model))
    return _out(state)


@router.get("/providers/{provider_id}/models", response_model=list[str])
async def provider_models(provider_id: str, state: StateDep) -> list[str]:
    try:
        return await state.runtime.models.list_models(provider_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:
        raise HTTPException(502, f"Couldn't list models: {type(e).__name__}: {e}") from e


@router.post("/test", response_model=TestOut)
async def test_model(body: TestIn, state: StateDep) -> TestOut:
    if body.model == DEMO_MODEL:
        return TestOut(ok=True, message="The offline demo model needs no key.", ms=0)
    ok, msg, ms = await state.runtime.models.test(body.model)
    return TestOut(ok=ok, message=msg, ms=ms)
