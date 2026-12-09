"""End to end through the HTTP API with the offline demo model: every building block and the learning loop."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from .conftest import wait_for, wait_run


def _demo(client: TestClient) -> int:
    r = client.post("/api/demo")
    assert r.status_code == 201, r.text
    pid: int = r.json()["id"]
    return pid


def _run(
    client: TestClient, pid: int, agent: str, input: str = "", *, decide: str = "approve", note: str = ""
) -> dict[str, Any]:
    """Run an agent to the end; when it pauses for approval, ``decide`` every request (approve / reject)."""
    r = client.post(f"/api/projects/{pid}/agents/{agent}/runs", json={"input": input})
    assert r.status_code == 202, r.text
    run = wait_run(client, r.json()["id"], waiting=True)
    while run["status"] == "waiting":
        for a in run["actions"]:
            if a["status"] == "pending":
                d = client.post(f"/api/actions/{a['id']}/{decide}", json={"note": note})
                assert d.status_code == 200, d.text
        run = wait_run(client, run["id"], waiting=True)
    assert run["status"] == "succeeded", run["error"]
    return run


def _idle(client: TestClient, pid: int) -> None:
    wait_for(
        client,
        f"/api/projects/{pid}/runs",
        lambda runs: all(r["status"] in ("succeeded", "failed", "waiting") for r in runs),
    )


def _wait_reply(client: TestClient, cid: int) -> dict[str, Any]:
    return wait_for(client, f"/api/conversations/{cid}", lambda c: c["messages"][-1]["status"] != "pending")


def test_learning_loop_and_building_blocks(client: TestClient) -> None:
    pid = _demo(client)
    agents = client.get(f"/api/projects/{pid}/agents").json()
    assert agents["invalid"] == {}
    slugs = {a["slug"] for a in agents["agents"]}
    assert {"analyst", "customer-success", "reliability", "explore", "triage"} <= slugs
    csm = next(a for a in agents["agents"] if a["slug"] == "customer-success")
    assert "Renewals at risk" in csm["goal"] and csm["approach"].startswith("1. ")
    assert csm["policy"]["approach"] == "auto_if_evals" and csm["learning"]["reflect"] == "0 5 * * 1"

    # 1. explore: knowledge arrives as proposals for review
    explore = _run(client, pid, "explore")
    assert "What I learned" in explore["document"]
    pending = client.get(f"/api/projects/{pid}/proposals").json()
    paths = {p["path"] for p in pending}
    assert {"baselines.md", "data-sources.md", "customers/copperleaf.md"} <= paths
    assert all(p["kind"] == "fact" and p["after"] for p in pending)
    for p in pending:
        assert client.post(f"/api/proposals/{p['id']}/accept", json={}).status_code == 200
    assert client.get(f"/api/projects/{pid}/files/customers/copperleaf.md").json()["kind"] == "fact"

    # 2. a recurring check: it pauses to ask before writing to the CRM, then finishes with the result
    r = client.post(f"/api/projects/{pid}/agents/customer-success/runs", json={})
    paused = wait_run(client, r.json()["id"], waiting=True)
    assert paused["status"] == "waiting", paused["error"]
    (action,) = paused["actions"]
    assert (action["source"], action["tool"], action["status"]) == ("crm", "log_task", "pending")
    assert action["tool_call_id"] and action["args"]["account_id"] == "copperleaf"
    assert client.post(f"/api/actions/{action['id']}/approve", json={"note": "go"}).status_code == 200
    check = wait_run(client, paused["id"])
    assert check["status"] == "succeeded", check["error"]
    assert "Created CRM follow-up task T-" in check["document"]
    (done,) = check["actions"]
    assert done["status"] == "approved" and done["result"]["value"]["status"] == "created"
    assert any(e["title"] == "Resumed after the approval decision" for e in check["events"])
    assert check["usage"]["requests"] >= 3
    keys = {f["key"].split(":")[0] for f in check["findings"]}
    assert {"copperleaf", "dunmore", "everfield", "granite"} <= keys
    assert "brightline" not in keys
    assert all(f["state"] == "new" for f in check["findings"])
    copperleaf = next(f for f in check["findings"] if f["key"].startswith("copperleaf"))
    assert "critical" in copperleaf["labels"]
    assert "```panel" in check["document"]
    assert check["panels"] and all(p["frames"] and not p["error"] for p in check["panels"])
    assert check["snapshot_id"] is not None

    # 3. chaining: the triage agent ran on the critical finding
    _idle(client, pid)
    triage = list(client.get(f"/api/projects/{pid}/runs?agent=triage").json())
    assert len(triage) == 1 and triage[0]["trigger"] == "agent" and triage[0]["parent_run_id"] == check["id"]
    assert "Triage brief" in client.get(f"/api/runs/{triage[0]['id']}").json()["document"]

    # 4. feedback → correction → the agent proposes a rule → accepted → next run respects it
    everfield = next(f for f in check["findings"] if f["key"].startswith("everfield"))
    r = client.post(
        f"/api/findings/{everfield['id']}/feedback",
        json={
            "verdict": "not_useful",
            "note": "Expected: Everfield is migrating their tracking SDK this week.",
        },
    )
    assert r.status_code == 200
    comments = client.get(f"/api/projects/{pid}/comments").json()
    assert comments[0]["kind"] == "correction" and comments[0]["conversation_id"]
    conv = _wait_reply(client, comments[0]["conversation_id"])
    assert conv["messages"][-1]["status"] == "done", conv["messages"][-1]["content"]
    rule = next(p for p in conv["proposals"] if p["path"].startswith("rules/"))
    assert rule["kind"] == "rule" and everfield["key"] in rule["content"]
    assert client.post(f"/api/proposals/{rule['id']}/accept", json={}).status_code == 200

    check2 = _run(client, pid, "customer-success", decide="reject", note="Jonas called them yesterday")
    states = {f["key"]: f["state"] for f in check2["findings"]}
    assert states[everfield["key"]] == "resolved"
    assert states[copperleaf["key"]] == "ongoing"
    assert "known/expected" in check2["document"] or "expected" in check2["document"]
    assert "No CRM follow-up task was created" in check2["document"]
    assert "Jonas called them yesterday" in check2["document"]
    _idle(client, pid)

    # 6. reflection ("dreaming"): the feedback becomes part of the agent's approach, gated by its tests
    r = client.post(f"/api/projects/{pid}/agents/customer-success/reflect")
    assert r.status_code == 202, r.text
    reflection = wait_run(client, r.json()["id"])
    assert reflection["status"] == "succeeded", reflection["error"]
    assert reflection["trigger"] == "reflect" and reflection["findings"] == []
    (approach_change,) = reflection["proposals"]
    assert approach_change["path"] == "agents/customer-success.md"
    learned = wait_for(
        client,
        f"/api/projects/{pid}/agents/customer-success/learning",
        lambda d: bool(d["approach_history"]) and d["approach_history"][0]["author"] != "system",
    )
    change = learned["approach_history"][0]
    assert change["author"] == "agent:customer-success" and "everfield" in change["after"].lower()
    assert "everfield" not in change["before"].lower()
    proposal = client.get(f"/api/projects/{pid}/proposals?status=all").json()
    resolved = next(p for p in proposal if p["id"] == approach_change["id"])
    assert resolved["resolution"] == "auto-applied (evals passed)", resolved
    agent = client.get(f"/api/projects/{pid}/agents/customer-success").json()
    assert "Renewals at risk" in agent["goal"]  # the goal is untouched
    assert agent["last_reflection"]["id"] == reflection["id"]
    assert agent["last_run"]["trigger"] != "reflect"
    _idle(client, pid)

    # 5. the home view aggregates agents and open findings
    home = client.get(f"/api/projects/{pid}/home").json()
    assert home["findings"][0]["labels"][0] == "critical"
    assert all(f["state"] != "resolved" for f in home["findings"])


def test_dashboards_and_queries(client: TestClient) -> None:
    pid = _demo(client)
    dashes = client.get(f"/api/projects/{pid}/dashboards").json()
    assert {d["slug"] for d in dashes} == {"customer-health", "portfolio"}

    rendered = client.get(f"/api/projects/{pid}/dashboards/customer-health/render?customer=dunmore").json()
    var = rendered["variables"][0]
    assert var["name"] == "customer" and var["value"] == "dunmore" and len(var["options"]) == 6
    for p in rendered["panels"]:
        assert p["error"] is None, (p["spec"]["title"], p["error"])
        assert p["frames"] and p["frames"][0]["fields"]
    adoption = next(p for p in rendered["panels"] if p["spec"]["title"] == "Feature adoption")
    assert [f["name"] for f in adoption["frames"][0]["fields"]] == ["feature", "adoption"]

    default = client.get(f"/api/projects/{pid}/dashboards/customer-health/render").json()
    assert default["variables"][0]["value"] == "brightline"

    q = client.post(
        f"/api/projects/{pid}/query",
        json={
            "query": {
                "source": "warehouse",
                "tool": "daily_usage",
                "args": {"account_id": "${c}", "days": 3},
            },
            "variables": {"c": "granite"},
        },
    ).json()
    assert q["error"] is None
    date_field = q["frames"][0]["fields"][1]
    assert date_field["name"] == "date" and date_field["type"] == "time"
    bad = client.post(f"/api/projects/{pid}/query", json={"query": {"code": "1/0"}}).json()
    assert "ZeroDivisionError" in bad["error"]

    # dashboards are files: invalid edits are refused, valid ones versioned
    r = client.put(
        f"/api/projects/{pid}/files/dashboards/broken.yaml",
        json={"content": "title: x\npanels: [{viz: bar}]"},
    )
    assert r.status_code == 422 and "query or inline data" in r.text


def test_evals_snapshots_and_proposal_evaluation(client: TestClient) -> None:
    pid = _demo(client)
    check = _run(client, pid, "customer-success")
    _idle(client, pid)

    # all demo cases against the live (deterministic) sources
    ev = client.post(f"/api/projects/{pid}/evals/run", json={"agent": "customer-success"}).json()
    ev = wait_for(client, f"/api/eval-runs/{ev['id']}", lambda e: e["status"] in ("done", "failed"))
    assert ev["status"] == "done", ev["error"]
    by_case = {r["case"].rsplit("/", 1)[-1]: r for r in ev["results"]}
    assert by_case["finds-planted-situations.yaml"]["passed"] is True
    assert by_case["quiet-on-healthy-customers.yaml"]["passed"] is True
    assert by_case["actionable.yaml"]["passed"] is None  # judge needs a real model
    assert ev["summary"] == {"total": 3, "current": 2}

    # a run becomes a test case that replays its recorded data
    r = client.post(
        f"/api/runs/{check['id']}/case",
        json={"title": "Copperleaf risk", "expect": [{"finding": "copperleaf"}]},
    )
    assert r.status_code == 201, r.text
    path = r.json()["path"]
    case = client.get(f"/api/projects/{pid}/files/{path}").json()
    assert f"snapshot: {check['snapshot_id']}" in case["content"]
    ev2 = client.post(f"/api/projects/{pid}/evals/run", json={"cases": [path]}).json()
    ev2 = wait_for(client, f"/api/eval-runs/{ev2['id']}", lambda e: e["status"] in ("done", "failed"))
    assert ev2["results"][0]["passed"] is True, ev2["results"]
    replay = client.get(f"/api/runs/{ev2['results'][0]['run_id']}").json()
    assert replay["trigger"] == "eval"
    assert not any("not in the snapshot" in e["title"] for e in replay["events"])

    # eval runs never write: no proposals, no findings history, no chained runs
    assert client.get(f"/api/projects/{pid}/runs?agent=triage").json().__len__() == 1

    # a proposed rule that would hide a real issue is caught by the evals
    dunmore_key = next(f["key"] for f in check["findings"] if f["key"].startswith("dunmore"))
    prop = client.post(
        f"/api/projects/{pid}/proposals/rules/ignore-dunmore.md",
        json={
            "content": f"Don't report `{dunmore_key}`: it is expected and not actionable.",
            "reason": "test",
        },
    ).json()
    ev3 = client.post(f"/api/proposals/{prop['id']}/evaluate").json()
    ev3 = wait_for(client, f"/api/eval-runs/{ev3['id']}", lambda e: e["status"] in ("done", "failed"))
    assert ev3["status"] == "done", ev3["error"]
    variants = {(r["case"].rsplit("/", 1)[-1], r["variant"]) for r in ev3["results"]}
    assert ("finds-planted-situations.yaml", "proposed") in variants
    assert ev3["summary"]["regressions"] == ["evals/customer-success/finds-planted-situations.yaml"]
    shown = client.get(f"/api/projects/{pid}/proposals").json()
    assert next(p for p in shown if p["id"] == prop["id"])["eval"]["id"] == ev3["id"]


def test_policies_actions_webhooks_and_validation(client: TestClient) -> None:
    pid = _demo(client)
    token = client.get(f"/api/projects/{pid}").json()["webhook_token"]

    # policy: the analyst may write facts on its own
    r = client.put(f"/api/projects/{pid}/agents/analyst", json={"policy": {"facts": "auto"}})
    assert r.status_code == 200 and r.json()["policy"]["facts"] == "auto"
    conv = client.post(
        f"/api/projects/{pid}/conversations",
        json={
            "agent": "analyst",
            "message": "FYI: Granite is merging with another company in Q1, remember that",
        },
    ).json()
    conv = _wait_reply(client, conv["id"])
    assert conv["proposals"][0]["status"] == "accepted"
    assert conv["proposals"][0]["resolution"] == "auto-applied (policy)"
    assert "merging" in client.get(f"/api/projects/{pid}/files/customers/granite.md").json()["content"]
    history = client.get(f"/api/projects/{pid}/history?path=customers/granite.md").json()
    assert history[0]["author"] == "agent:analyst"
    undo = client.post(f"/api/revisions/{history[0]['id']}/revert")
    assert undo.status_code == 200
    assert client.get(f"/api/projects/{pid}/files/customers/granite.md").status_code == 404

    # webhooks only for agents with a webhook trigger, and only with the right token
    assert client.post("/api/hooks/acme-saas/reliability?token=nope", json={}).status_code == 404
    assert client.post(f"/api/hooks/acme-saas/explore?token={token}", json={}).status_code == 403
    r = client.post(f"/api/hooks/acme-saas/reliability?token={token}", json={"alert": "checkout-sync errors"})
    assert r.status_code == 202
    hooked = wait_run(client, r.json()["run_id"])
    assert hooked["trigger"] == "webhook" and "checkout-sync errors" in hooked["input"]

    # agent definitions are validated, presets create working agents
    bad = client.put(
        f"/api/projects/{pid}/agents/analyst", json={"triggers": [{"type": "schedule", "cron": "nope"}]}
    )
    assert bad.status_code == 422
    r = client.put(
        f"/api/projects/{pid}/files/agents/broken.md", json={"content": "---\ntools: [teleport]\n---\nhi"}
    )
    assert r.status_code == 422
    created = client.post(
        f"/api/projects/{pid}/agents", json={"name": "Churn watch", "preset": "check"}
    ).json()
    assert created["slug"] == "churn-watch" and created["output"]["findings"] is True
    assert client.post(f"/api/projects/{pid}/agents/churn-watch/runs", json={}).status_code == 202
    assert client.post(f"/api/projects/{pid}/agents/churn-watch/runs", json={}).status_code == 409
    _idle(client, pid)


def test_new_project_starts_with_editable_defaults(client: TestClient) -> None:
    p = client.post("/api/projects", json={"name": "Mine"}).json()
    files = {f["path"]: f for f in client.get(f"/api/projects/{p['id']}/files").json()}
    assert "agents/analyst.md" in files and "playbooks/briefing-style.md" in files
    assert files["playbooks/briefing-style.md"]["kind"] == "playbook"
    assert all(f["error"] is None for f in files.values())
    presets = {x["key"] for x in client.get("/api/presets").json()}
    assert {"blank", "csm", "check", "explore", "analyst", "triage"} <= presets
