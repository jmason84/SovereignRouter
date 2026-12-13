"""Console Health, Alerts and Traces pages. The gateway is stubbed; no network."""
import re

import pytest

from test_console import ORIGIN, console, post, sign_in  # noqa: F401

ADMIN = "admin-test-key-123456"
ROUTES = {"enforced": True, "generated_at": 1_700_000_000, "routes": [
    {"id": "a/ok", "provider": "a", "lane": "paid", "resting": None, "requests_24h": 5, "failures_24h": 0, "avg_upstream_ms": 420, "last_request_ts": 1_700_000_000},
    {"id": "b/sick", "provider": "b", "lane": "public-only-free", "resting": "model", "requests_24h": 9, "failures_24h": 6, "avg_upstream_ms": None, "last_request_ts": None}]}
TRACES = {"traces": [{"ts": 1_700_000_000, "client": "hermes", "model": "a/ok", "lane": "paid", "level": 2, "task_class": "code", "status": 200,
                      "escalated": False, "upstream_failure": False, "latency_ms": {"upstream": 412.3, "classify": 1, "queue": 0},
                      "tokens": {"input": 10, "output": 20, "cached": 0}, "cost_usd": 0.00123,
                      "skipped": [{"model": "b/sick", "reason": "resting"}], "signals": []}]}
ALERTS = {"alerts": [{"ts": 1_700_000_000, "kind": "client_cost", "scope": "hermes", "message": "Hermes passed 80% of its target"}]}


@pytest.fixture
def views(console, monkeypatch):
    ui, client, keys, data = console
    seen = []

    def fake(path, key):
        seen.append((path, key))
        if key != ADMIN:
            return False, "The router rejected that admin key."
        return True, ROUTES if path.startswith("/admin/health") else TRACES if path.startswith("/admin/traces") else ALERTS
    monkeypatch.setattr(ui, "admin_get", fake)
    return ui, client, sign_in(client), seen


@pytest.mark.parametrize("path", ["/health", "/alerts", "/traces"])
def test_anonymous_is_sent_to_sign_in(console, path):
    _, client, _, _ = console
    assert client.get(path, follow_redirects=False).status_code == 303
    assert post(client, path, {"admin_key": ADMIN}).status_code == 303


def test_health_shows_resting_routes_first_and_never_stores_the_key(views):
    ui, client, csrf, seen = views
    assert "Every route" in client.get("/health").text
    text = post(client, "/health", {"csrf": csrf, "admin_key": ADMIN}).text
    assert text.index("b/sick") < text.index("a/ok") and "Resting (model)" in text and "1 resting" in text
    assert ADMIN not in text and ADMIN not in str(ui.db.execute("SELECT * FROM sessions").fetchall())
    assert seen[-1] == ("/admin/health", ADMIN)


def test_wrong_admin_key_and_missing_csrf(views):
    ui, client, csrf, seen = views
    bad = post(client, "/health", {"csrf": csrf, "admin_key": "wrong-key-123456"})
    assert bad.status_code == 502 and "rejected" in bad.text
    assert post(client, "/health", {"csrf": "x", "admin_key": ADMIN}).status_code == 403
    assert post(client, "/health", {"csrf": csrf, "admin_key": "short"}).status_code == 502


def test_traces_pass_safe_filters_only(views):
    ui, client, csrf, seen = views
    text = post(client, "/traces", {"csrf": csrf, "admin_key": ADMIN, "client": "hermes", "failed": "1", "model": "a/ok"}).text
    assert "hermes" in text and "b/sick: resting" in text and "$0.00123" in text
    assert seen[-1][0] == "/admin/traces?limit=100&client=hermes&model=a%2Fok&failed=1"
    post(client, "/traces", {"csrf": csrf, "admin_key": ADMIN, "client": "x&limit=9999 y", "model": "a b&c"})
    assert seen[-1][0] == "/admin/traces?limit=100"


def test_alerts_days_are_clamped_to_digits(views):
    ui, client, csrf, seen = views
    text = post(client, "/alerts", {"csrf": csrf, "admin_key": ADMIN, "days": "30"}).text
    assert "Hermes passed 80%" in text and seen[-1][0] == "/admin/alerts/recent?days=30"
    post(client, "/alerts", {"csrf": csrf, "admin_key": ADMIN, "days": "7;drop"})
    assert seen[-1][0] == "/admin/alerts/recent?days=7"


def test_views_are_in_the_nav(views):
    _, client, _, _ = views
    text = client.get("/health").text
    assert all(f'href="{p}"' in text for p in ("/health", "/alerts", "/traces"))


def test_admin_get_maps_errors(monkeypatch):
    import router_ui
    import urllib.error
    class Boom:
        def __init__(self, exc): self.exc = exc
        def open(self, *a, **k): raise self.exc
    for exc, expect in ((urllib.error.HTTPError("u", 401, "x", {}, None), "rejected"), (OSError("down"), "could not be reached")):
        monkeypatch.setattr(router_ui.urllib.request, "build_opener", lambda *a, e=exc: Boom(e))
        ok, text = router_ui.admin_get("/admin/health", ADMIN)
        assert not ok and expect in text
