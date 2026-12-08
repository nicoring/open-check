"""End-to-end: demo project → training → review → check → feedback → learning → re-check → chat."""

from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import wait_for, wait_run


def _demo(client: TestClient) -> tuple[int, int]:
    project = client.post("/api/demo").json()
    flows = client.get(f"/api/projects/{project['id']}/flows").json()
    return project["id"], flows[0]["id"]


def test_system_reports_demo_mode(client: TestClient) -> None:
    info = client.get("/api/system").json()
    assert info["demo_mode"] is True
    assert info["default_model"] == "demo"


def test_full_learning_loop(client: TestClient) -> None:
    pid, fid = _demo(client)
    assert client.post("/api/demo").json()["id"] == pid  # idempotent

    # --- training proposes knowledge, a human reviews it
    run = client.post(f"/api/flows/{fid}/runs", json={"kind": "training"}).json()
    assert run["status"] in ("queued", "running")
    run = wait_run(client, run["id"])
    assert run["status"] == "succeeded", run["error"]
    assert run["training"]["learnings"]
    assert any(e["type"] == "code" for e in run["events"])
    pending = client.get(f"/api/projects/{pid}/wiki/proposals").json()
    assert len(pending) == 8
    assert pending[0]["after"] and pending[0]["current"] is None
    for p in pending[:-1]:
        assert client.post(f"/api/wiki/proposals/{p['id']}/accept", json={}).json()["status"] == "accepted"
    assert client.post(f"/api/wiki/proposals/{pending[-1]['id']}/reject").json()["status"] == "rejected"
    assert client.post(f"/api/wiki/proposals/{pending[-1]['id']}/accept", json={}).status_code == 409
    pages = {p["path"] for p in client.get(f"/api/projects/{pid}/wiki").json()}
    assert {"overview.md", "baselines.md", "customers/copperleaf.md"} <= pages

    # --- the first check finds the planted situations
    run = wait_run(client, client.post(f"/api/flows/{fid}/runs", json={}).json()["id"])
    assert run["status"] == "succeeded", run["error"]
    keys = {i["key"]: i for i in run["insights"]}
    assert set(keys) == {
        "copperleaf:churn-risk",
        "dunmore:checkout-sync-errors",
        "everfield:tracking-gap",
        "granite:expansion",
    }
    assert keys["copperleaf:churn-risk"]["severity"] == "critical"
    assert all(i["state"] == "new" for i in run["insights"])
    assert {b["type"] for b in run["report"]["blocks"]} >= {"kpis", "entities", "timeseries"}
    assert run["insights"][0]["key"] == "copperleaf:churn-risk"  # most severe first

    # --- feedback with a note becomes a knowledge proposal; accepting it teaches the agent
    tracking = keys["everfield:tracking-gap"]
    fb = client.post(
        f"/api/insights/{tracking['id']}/feedback",
        json={
            "feedback": "not_useful",
            "note": "Expected: Everfield is migrating their tracking SDK this week.",
        },
    ).json()
    assert fb["feedback"] == "not_useful"
    props = client.get(f"/api/projects/{pid}/wiki/proposals").json()
    assert len(props) == 1 and props[0]["source"] == "feedback"
    assert "`everfield:tracking-gap`" in props[0]["content"]
    client.post(f"/api/wiki/proposals/{props[0]['id']}/accept", json={})

    run2 = wait_run(client, client.post(f"/api/flows/{fid}/runs", json={}).json()["id"])
    states = {i["key"]: i["state"] for i in run2["insights"]}
    assert states == {
        "copperleaf:churn-risk": "ongoing",
        "dunmore:checkout-sync-errors": "ongoing",
        "granite:expansion": "ongoing",
        "everfield:tracking-gap": "resolved",
    }
    assert any("knowledge base" in c for c in run2["report"]["all_clear"])
    history = client.get(f"/api/flows/{fid}/insights/copperleaf:churn-risk/history").json()
    assert [h["state"] for h in history] == ["ongoing", "new"]

    # --- the briefing aggregates across flows
    briefing = client.get(f"/api/projects/{pid}/briefing").json()
    assert briefing["health"] == "critical"
    assert briefing["top_insights"][0]["key"] == "copperleaf:churn-risk"
    assert "everfield:tracking-gap" not in {i["key"] for i in briefing["top_insights"]}
    projects = client.get("/api/projects").json()
    assert projects[0]["health"] == "critical"

    # --- drill-down chat: investigate, then teach
    conv = client.post(
        f"/api/projects/{pid}/conversations",
        json={
            "run_id": run2["id"],
            "insight_key": "copperleaf:churn-risk",
            "message": "What is going on here?",
        },
    ).json()
    conv = wait_for(
        client, f"/api/conversations/{conv['id']}", lambda d: d["messages"][-1]["status"] != "pending"
    )
    answer = conv["messages"][-1]
    assert answer["status"] == "done"
    assert "Copperleaf Health" in answer["content"]
    assert any(st["type"] == "code" for st in answer["steps"])

    client.post(
        f"/api/conversations/{conv['id']}/messages",
        json={"content": "FYI: Copperleaf's champion left last month, so keep an eye on their exec sponsor."},
    )
    conv = wait_for(
        client, f"/api/conversations/{conv['id']}", lambda d: d["messages"][-1]["status"] != "pending"
    )
    assert "Knowledge" in conv["messages"][-1]["content"]
    assert len(conv["proposals"]) == 1
    assert conv["proposals"][0]["page"] == "customers/copperleaf.md"
    assert len(conv["messages"]) == 4


def test_validation_errors(client: TestClient) -> None:
    pid, fid = _demo(client)
    r = client.patch(f"/api/flows/{fid}", json={"schedule": "every morning"})
    assert r.status_code == 422
    r = client.patch(f"/api/flows/{fid}", json={"connector_ids": [999]})
    assert r.status_code == 422
    r = client.post(f"/api/projects/{pid}/connectors", json={"name": "Bad Name", "kind": "mcp"})
    assert r.status_code == 422
    r = client.post(
        f"/api/projects/{pid}/connectors", json={"name": "crm", "kind": "demo", "config": {"source": "crm"}}
    )
    assert r.status_code == 409
    r = client.post(f"/api/projects/{pid}/connectors", json={"name": "mine", "kind": "mcp", "config": {}})
    assert r.status_code == 422
    assert client.get("/api/projects/999").status_code == 404
    r = client.put(f"/api/projects/{pid}/wiki/page", json={"path": "///", "content": "x"})
    assert r.status_code == 422


def test_connector_crud_and_test(client: TestClient) -> None:
    pid = client.post("/api/projects", json={"name": "My Product"}).json()["id"]
    assert client.get(f"/api/projects/{pid}").json()["slug"] == "my-product"
    c = client.post(
        f"/api/projects/{pid}/connectors",
        json={"name": "support", "kind": "demo", "description": "Tickets", "config": {"source": "support"}},
    ).json()
    result = client.post(f"/api/connectors/{c['id']}/test").json()
    assert result["ok"] is True
    assert {t["name"] for t in result["tools"]} == {"list_tickets", "nps_responses"}
    flow = client.post(f"/api/projects/{pid}/flows", json={"name": "F", "connector_ids": [c["id"]]}).json()
    assert flow["effective_model"] == "demo"
    client.delete(f"/api/connectors/{c['id']}")
    assert client.get(f"/api/flows/{flow['id']}").json()["connector_ids"] == []

    # a run with non-demo sources and the demo model explains that a real model is needed
    run = wait_run(client, client.post(f"/api/flows/{flow['id']}/runs", json={}).json()["id"])
    assert run["status"] == "succeeded"
    assert "No LLM configured" in run["report"]["headline"]


def test_wiki_edit_history_revert(client: TestClient) -> None:
    pid = client.post("/api/projects", json={"name": "W"}).json()["id"]
    client.put(f"/api/projects/{pid}/wiki/page", json={"path": "Notes", "content": "# Notes\none"})
    client.put(f"/api/projects/{pid}/wiki/page", json={"path": "notes.md", "content": "# Notes\ntwo"})
    page = client.get(f"/api/projects/{pid}/wiki/page", params={"path": "notes.md"}).json()
    assert page["content"].strip() == "# Notes\ntwo" and page["title"] == "Notes"
    hist = client.get(f"/api/projects/{pid}/wiki/history", params={"path": "notes.md"}).json()
    assert len(hist) == 2
    client.post(f"/api/wiki/revisions/{hist[0]['id']}/revert")
    page = client.get(f"/api/projects/{pid}/wiki/page", params={"path": "notes.md"}).json()
    assert page["content"].strip() == "# Notes\none"
    client.delete(f"/api/projects/{pid}/wiki/page", params={"path": "notes.md"})
    assert client.get(f"/api/projects/{pid}/wiki/page", params={"path": "notes.md"}).status_code == 404
