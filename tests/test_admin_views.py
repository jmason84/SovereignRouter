"""Gateway read-only admin views the console uses: /admin/health, /admin/traces, /admin/alerts/recent."""
import time

from conftest import auth, chat_body


def test_all_three_need_the_admin_key(client):
    for path in ("/admin/health", "/admin/traces", "/admin/alerts/recent"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=auth("hermes")).status_code == 401
        assert client.get(path, headers=auth("admin")).status_code == 200


def test_health_lists_enabled_routes_with_24h_outcomes(client, app):
    assert client.post("/v1/chat/completions", json=chat_body("hello there"), headers=auth("hermes")).status_code == 200
    body = client.get("/admin/health", headers=auth("admin")).json()
    ids = {r["id"] for r in body["routes"]}
    assert ids == {e.id for e in app.state.registry.entries if e.enabled}
    used = [r for r in body["routes"] if r["requests_24h"]]
    assert len(used) == 1 and used[0]["failures_24h"] == 0 and used[0]["last_request_ts"]
    assert all(r["resting"] is None for r in body["routes"])


def test_traces_are_newest_first_filterable_and_hold_no_prompt_text(client):
    for text in ("first secret-ish question", "second secret-ish question"):
        client.post("/v1/chat/completions", json=chat_body(text), headers=auth("hermes"))
    client.post("/v1/chat/completions", json=chat_body("third"), headers=auth("n8n"))
    r = client.get("/admin/traces", headers=auth("admin"))
    traces = r.json()["traces"]
    assert len(traces) == 3 and [t["ts"] for t in traces] == sorted((t["ts"] for t in traces), reverse=True)
    assert "secret-ish" not in r.text
    only = client.get("/admin/traces?client=n8n", headers=auth("admin")).json()["traces"]
    assert [t["client"] for t in only] == ["n8n"]
    assert len(client.get("/admin/traces?limit=2", headers=auth("admin")).json()["traces"]) == 2
    assert client.get("/admin/traces?failed=1", headers=auth("admin")).json()["traces"] == []


def test_recent_alerts_do_not_count_as_a_heartbeat(client, app):
    app.state.store.add_alert("test_kind", "scope-x", "dedup-1", "something happened", time.time())
    before = app.state.store.last_poll_ts()
    client.get("/admin/alerts/recent", headers=auth("admin"))
    assert app.state.store.last_poll_ts() == before
    body = client.get("/admin/alerts/recent?days=7", headers=auth("admin")).json()
    assert [a["message"] for a in body["alerts"]] == ["something happened"]
