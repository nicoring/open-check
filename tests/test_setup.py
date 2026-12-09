"""Model providers, the setup assistant and saved snippets."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from .conftest import wait_for


def _registry(client: TestClient) -> Any:
    app: Any = client.app
    return app.state.oc.runtime.models


def _project(client: TestClient) -> int:
    return client.post("/api/projects", json={"name": "Setup", "demo": False}).json()["id"]


def test_model_providers(client: TestClient) -> None:
    llm = client.get("/api/llm").json()
    assert llm["providers"] == [] and llm["effective_model"] == "demo"
    assert client.put("/api/llm/providers/anthropic", json={"kind": "anthropic"}).status_code == 422
    r = client.put(
        "/api/llm/providers/anthropic", json={"kind": "anthropic", "api_key": "sk-ant-secret-1234"}
    )
    llm = r.json()
    assert llm["providers"][0]["key_hint"] == "…1234" and "secret" not in r.text
    # keeps the key when only other fields change; the settings default ('demo') still wins
    llm = client.put("/api/llm/providers/anthropic", json={"kind": "anthropic"}).json()
    assert llm["providers"][0]["has_key"] and llm["effective_model"] == "demo"
    # without the settings default, a new provider starts with its smallest model
    _registry(client).settings.default_model = None
    assert client.get("/api/llm").json()["effective_model"] == "anthropic:claude-haiku-5-5"
    _registry(client).settings.default_model = "demo"
    assert "anthropic:claude-haiku-5-5" in llm["suggestions"]
    llm = client.put("/api/llm/default", json={"model": "anthropic:claude-haiku-5-5"}).json()
    assert llm["effective_model"] == "anthropic:claude-haiku-5-5"
    assert client.get("/api/system").json()["default_model"] == "anthropic:claude-haiku-5-5"
    assert client.put("/api/llm/providers/local", json={"kind": "openai_compatible"}).status_code == 422
    client.put(
        "/api/llm/providers/ollama",
        json={"kind": "openai_compatible", "base_url": "http://localhost:11434/v1"},
    )
    llm = client.delete("/api/llm/providers/anthropic").json()
    assert [p["id"] for p in llm["providers"]] == ["ollama"] and llm["default_model"] is None


def test_registry_builds_models(client: TestClient) -> None:
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.models.openai import OpenAIChatModel

    client.put("/api/llm/providers/anthropic", json={"kind": "anthropic", "api_key": "sk-ant-x-12345678"})
    client.put(
        "/api/llm/providers/ollama",
        json={"kind": "openai_compatible", "base_url": "http://localhost:11434/v1"},
    )
    reg = _registry(client)
    assert isinstance(reg.build("anthropic:claude-haiku-5-5"), AnthropicModel)
    assert isinstance(reg.build("ollama:llama3.3"), OpenAIChatModel)
    assert reg.build("openai:gpt-5") == "openai:gpt-5"  # not configured here: pydantic-ai reads the env


def test_setup_assistant_builds_source_and_agent(client: TestClient) -> None:
    pid = _project(client)
    conv = client.post(
        f"/api/projects/{pid}/conversations",
        json={
            "agent": "builder",
            "message": "An agent with the public Hacker News API that summarizes the latest trends and "
            "shares especially interesting articles",
        },
    ).json()
    assert conv["agent"] == "builder"
    conv = wait_for(
        client, f"/api/conversations/{conv['id']}", lambda c: c["messages"][-1]["status"] != "pending"
    )
    assert conv["messages"][-1]["status"] == "done", conv["messages"][-1]
    steps = [s["title"] for s in conv["messages"][-1]["steps"]]
    assert "Created source hackernews" in steps and "hackernews.top_stories" in steps

    sources = client.get(f"/api/projects/{pid}/connectors").json()
    hn = next(s for s in sources if s["name"] == "hackernews")
    assert hn["kind"] == "http" and hn["config"]["base_url"].startswith("https://hacker-news")

    (draft,) = conv["proposals"]
    assert draft["path"] == "agents/hn-trends.md" and draft["status"] == "pending"
    assert client.post(f"/api/proposals/{draft['id']}/accept", json={}).status_code == 200
    agent: dict[str, Any] = client.get(f"/api/projects/{pid}/agents/hn-trends").json()
    assert agent["sources"] == ["hackernews"] and "trends" in agent["goal"]
    assert agent["approach"].startswith("1.") and agent["triggers"][0]["cron"] == "0 7 * * *"
    assert agent["policy"]["approach"] == "auto_if_evals"


def test_setup_assistant_without_a_model_explains(client: TestClient) -> None:
    pid = _project(client)
    conv = client.post(
        f"/api/projects/{pid}/conversations", json={"agent": "builder", "message": "Watch my Stripe revenue"}
    ).json()
    conv = wait_for(
        client, f"/api/conversations/{conv['id']}", lambda c: c["messages"][-1]["status"] != "pending"
    )
    assert "Models & keys" in conv["messages"][-1]["content"]
