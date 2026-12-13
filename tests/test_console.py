"""Operator console: settings, provider key writer and price calculator."""
import json
import os
import re
import socketserver
import stat
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "console" / "src"))
import keywriter  # noqa: E402

ORIGIN = "https://router.launchcollective.org"
OLD, NEW = "test-old-key-000000", "test-new-key-111111"
PASSWORD = "initial-test-password"


@pytest.fixture
def console(monkeypatch, tmp_path):
    keys, data = tmp_path / "keys", tmp_path / "data"
    keys.mkdir()
    data.mkdir()
    (data / "initial-password").write_text(PASSWORD)
    # AF_UNIX paths are length limited, so keep the socket path short.
    short = tempfile.mkdtemp(prefix="kw", dir="/tmp")
    sock = os.path.join(short, "k.sock")
    monkeypatch.setattr(keywriter, "KEY_DIR", keys)
    server = socketserver.UnixStreamServer(sock, keywriter.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("UI_DATA", str(data))
    monkeypatch.setenv("KEY_SOCKET", sock)
    monkeypatch.setenv("KEEPER_DATA", str(data))
    monkeypatch.setenv("KEEPER_APPROVALS", str(data / "approvals.json"))
    sys.modules.pop("router_ui", None)
    import router_ui
    registry = json.loads((ROOT / "src" / "registry.json").read_text())
    monkeypatch.setattr(router_ui, "inventory", lambda name: registry["models"])
    with TestClient(router_ui.app, base_url=ORIGIN) as client:
        yield router_ui, client, keys, data
    server.shutdown()
    server.server_close()


def post(client, path, fields, origin=ORIGIN):
    return client.post(path, data=fields, headers={"origin": origin}, follow_redirects=False)


def sign_in(client):
    assert post(client, "/login", {"username": "jordan", "password": PASSWORD}).status_code == 303
    return re.search('name=csrf value="([^"]+)', client.get("/").text)[1]


def test_anonymous_is_redirected(console):
    _, client, keys, _ = console
    for path in ("/settings", "/settings/keys", "/settings/password", "/pricing"):
        assert client.get(path, follow_redirects=False).status_code == 303, path
    for path in ("/settings/keys/save", "/settings/keys/undo",
                 "/settings/keys/reload", "/settings/password"):
        assert post(client, path, {"provider": "groq", "key": NEW}).status_code == 303, path
    assert not list(keys.iterdir())


def test_save_replace_undo_never_shows_keys(console):
    _, client, keys, _ = console
    csrf = sign_in(client)
    fields = {"csrf": csrf, "provider": "groq", "key": OLD}
    first = post(client, "/settings/keys/save", fields)
    assert first.status_code == 200 and OLD not in first.text
    path = keys / "groq.key"
    assert path.read_text() == OLD + "\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    second = post(client, "/settings/keys/save", {**fields, "key": NEW})
    assert path.read_text() == NEW + "\n" and NEW not in second.text
    listing = client.get("/settings/keys").text
    assert OLD not in listing and NEW not in listing and "Restore previous key" in listing
    assert post(client, "/settings/keys/undo", fields | {"key": ""}).status_code == 200
    assert path.read_text() == OLD + "\n"
    # The gateway loads only *.key, so backups and temporaries must not match.
    assert [p.name for p in keys.iterdir() if p.suffix == ".key"] == ["groq.key"]


def test_save_needs_session_csrf_origin_and_known_provider(console):
    _, client, keys, _ = console
    csrf = sign_in(client)
    fields = {"csrf": csrf, "provider": "groq", "key": NEW}
    assert post(client, "/settings/keys/save", {**fields, "csrf": "wrong"}).status_code == 403
    assert post(client, "/settings/keys/save", fields, origin="https://evil.example").status_code == 403
    for provider in ("../client-keys", "client-keys.txt", "nope", ""):
        assert post(client, "/settings/keys/save", {**fields, "provider": provider}).status_code == 400
    assert post(client, "/settings/keys/save", {**fields, "key": "has a space here"}).status_code == 400
    assert not list(keys.iterdir())


def test_repeated_wrong_current_password_locks_password_change(console):
    _, client, _, _ = console
    fields = {"csrf": sign_in(client), "password": "wrong", "new": "a-brand-new-password", "again": "a-brand-new-password"}
    for _ in range(5):
        assert post(client, "/settings/password", fields).status_code == 401
    assert post(client, "/settings/password", {**fields, "password": PASSWORD}).status_code == 429


def test_only_password_change_asks_for_the_console_password(console):
    _, client, _, data = console
    sign_in(client)
    assert 'name=password' not in client.get("/settings/keys").text
    assert 'name=password' in client.get("/settings/password").text


def test_reload_forwards_admin_key_without_showing_it(console, monkeypatch):
    _, client, _, _ = console
    csrf = sign_in(client)
    seen = []

    def fake(admin_key):
        seen.append(admin_key)
        return {"ok": True, "models": 3}

    monkeypatch.setattr(keywriter, "reload_router", fake)
    reply = post(client, "/settings/keys/reload", {"csrf": csrf, "admin_key": "test-admin-key-222"})
    assert seen == ["test-admin-key-222"]
    assert "reloaded" in reply.text and "test-admin-key-222" not in reply.text


def test_password_change(console):
    _, client, _, data = console
    csrf = sign_in(client)
    new = "a-brand-new-password"
    short = {"csrf": csrf, "password": PASSWORD, "new": "short", "again": "short"}
    assert post(client, "/settings/password", short).status_code == 400
    assert post(client, "/settings/password",
                {"csrf": csrf, "password": PASSWORD, "new": new, "again": new}).status_code == 200
    assert not (data / "initial-password").exists()
    assert post(client, "/login", {"username": "jordan", "password": PASSWORD}).status_code == 401
    assert post(client, "/login", {"username": "jordan", "password": new}).status_code == 303


def test_price_arithmetic_matches_gateway(console):
    router_ui = console[0]
    sys.path.insert(0, str(ROOT / "src"))
    from registry import load_registry
    raw = {m["id"]: m for m in json.loads((ROOT / "src" / "registry.json").read_text())["models"]}
    for entry in load_registry(ROOT / "src" / "registry.json").entries:
        assert router_ui.request_cost(raw[entry.id], 5000, 700, 1200) == pytest.approx(
            entry.estimate_cost(5000, 700, 1200)), entry.id


def test_pricing_page(console):
    _, client, _, _ = console
    sign_in(client)
    reply = client.get("/pricing?category=code&minimum=1&requests=10&input_tokens=100&output_tokens=100")
    assert reply.status_code == 200 and "10 requests" in reply.text
    assert client.get("/pricing?category=<script>").status_code == 200


def test_review_queue_merges_aliases_and_types(console):
    router_ui = console[0]

    def model(ident, aliases=(), configured=False, capabilities=None):
        return {"id": ident, "aliases": list(aliases), "configured": configured,
                "evidence": "Authenticated listing", "capabilities": capabilities or {}}

    models = [
        model("big-2512", ["big-latest"]), model("big-latest", ["big-2512"]),
        model("used-2501", ["used-latest"], configured=True), model("used-latest", ["used-2501"]),
        model("mistral-embed", capabilities={"embedding": True}), model("whisper-large"),
        model("cheap-chat"),
    ]
    cards = {"cheap-chat": {"cost": {"input": 0.1, "output": 0.2}, "limit": {"context": 8000}}}
    found = {c["id"]: c for c in router_ui.review_candidates("x", models, cards)}
    assert list(found)[0] == "cheap-chat" and found["cheap-chat"]["context"] == 8000
    assert found["big-2512"]["also"] == ["big-latest"]
    assert "used-latest" not in found and "used-2501" not in found
    assert found["mistral-embed"]["kind"] == "embedding"
    assert found["whisper-large"]["kind"] == "speech"


def test_review_page_with_saved_discovery_data(console, monkeypatch):
    router_ui, client, _, _ = console
    evidence = ROOT / "ops/handoffs/2026-12-08/evidence/review.json"
    original = Path.read_text

    def read_text(self, *args, **kwargs):
        target = evidence if str(self) == "/discovery/review.json" else self
        return original(target, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(router_ui, "public_catalog", lambda: {})
    sign_in(client)
    reply = client.get("/review?provider=mistral")
    assert reply.status_code == 200 and "Not yet configured" in reply.text
    assert "codestral-embed" not in reply.text
    assert "codestral-embed" in client.get("/review?provider=mistral&kind=embedding").text


def test_paid_approval_needs_session_and_a_queued_model(console):
    _, client, _, data = console
    assert client.get("/approvals", follow_redirects=False).status_code == 303
    (data / "queue.json").write_text(json.dumps([{"key": "openrouter|v/m", "provider": "openrouter", "model": "v/m",
                                                  "input": 1.0, "output": 2.0, "context": 8000, "test_usd": 0.1}]))
    csrf = sign_in(client)
    assert "v/m" in client.get("/approvals").text
    assert 'name=password' not in client.get("/approvals").text
    assert post(client, "/approvals", {"csrf": "bad", "m0": "openrouter|v/m"}).status_code == 403
    assert not (data / "approvals.json").exists()
    assert post(client, "/approvals", {"csrf": csrf, "m0": "other|thing"}).status_code == 400
    assert post(client, "/approvals", {"csrf": csrf, "m0": "openrouter|v/m"}).status_code == 200
    saved = data / "approvals.json"
    assert [a["key"] for a in json.loads(saved.read_text())] == ["openrouter|v/m"]
    assert stat.S_IMODE(saved.stat().st_mode) == 0o644


def test_paid_approval_persists_safe_batch_correlation(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("UI_DATA", str(tmp_path))
    monkeypatch.setenv("KEEPER_DATA", str(tmp_path))
    approvals = tmp_path / "approvals.json"
    monkeypatch.setenv("KEEPER_APPROVALS", str(approvals))
    (tmp_path / "initial-password").write_text(PASSWORD)
    (tmp_path / "queue.json").write_text(json.dumps([{"key": "openrouter|v/one"}, {"key": "openrouter|v/two"}]))
    legacy = {"key": "openrouter|v/legacy", "at": 1}
    approvals.write_text(json.dumps([legacy]))
    sys.modules.pop("router_ui", None)
    import router_ui as ui

    client = TestClient(ui.app, base_url=ORIGIN)
    fields = {"m0": "openrouter|v/one", "m1": "openrouter|v/two"}
    assert post(client, "/approvals", fields).status_code == 303
    assert post(client, "/login", {"username": "jordan", "password": PASSWORD}).status_code == 303
    csrf = ui.db.execute("SELECT csrf FROM sessions").fetchone()[0]
    assert post(client, "/approvals", {**fields, "csrf": "bad"}).status_code == 403
    assert post(client, "/approvals", {**fields, "csrf": csrf}, origin="https://evil.example").status_code == 403
    viewer_password = "viewer-test-password-1"
    assert post(client, "/settings/viewer/set", {
        "csrf": csrf, "password": PASSWORD, "new": viewer_password,
    }).status_code == 200
    viewer = TestClient(ui.app, base_url=ORIGIN)
    assert post(viewer, "/login", {"username": "viewer", "password": viewer_password}).status_code == 303
    viewer_csrf = ui.db.execute("SELECT csrf FROM sessions WHERE role='viewer'").fetchone()[0]
    assert post(viewer, "/approvals", {**fields, "csrf": viewer_csrf}).status_code == 403
    assert json.loads(approvals.read_text()) == [legacy]

    with caplog.at_level("INFO", logger="uvicorn.error"):
        response = post(client, "/approvals", {**fields, "csrf": csrf})
    assert response.status_code == 200
    preserved, first, second = json.loads(approvals.read_text())
    assert preserved == legacy
    assert [first["key"], second["key"]] == ["openrouter|v/one", "openrouter|v/two"]
    assert first["at"] == second["at"]
    reference = first["approval_id"]
    assert re.fullmatch("[0-9a-f]{32}", reference)
    assert reference == second["approval_id"] and reference in response.text
    assert first["account"] == second["account"] == "jordan"
    assert first["source"] == second["source"] == "operator_console"
    assert len([r for r in caplog.records if "paid_model_approval" in r.message]) == 1
    assert reference in caplog.text and first["key"] in caplog.text and second["key"] in caplog.text
    assert ui.db.execute("SELECT actor, ok FROM audit WHERE action='models.approve'").fetchall() == [
        ("jordan", 1),
    ]
    for secret in (PASSWORD, csrf, client.cookies.get("__Host-router")):
        assert secret not in approvals.read_text() and secret not in caplog.text


def test_policy_preview_apply_and_rollback(console, monkeypatch):
    ui, client, _, data = console
    monkeypatch.setenv("OPERATOR_POLICY_DB", str(data / "policy.sqlite"))
    monkeypatch.setattr(ui, "inventory", lambda name: [{"id": "hermes" if name == "clients" else "demo"}])
    assert client.get("/policy", follow_redirects=False).status_code == 303
    sign_in(client)
    body = client.get("/policy").text
    csrf = re.search(r'name=csrf value="([^"]+)', body)[1]
    fields = dict(csrf=csrf, action="warning", base="0", client="hermes", amount="2.50")
    preview = post(client, "/policy/preview", fields).text
    assert "USD 2.50" in preview and 'name=password' not in preview
    assert ui.operator_policy.current()[0] == 0
    assert post(client, "/policy/apply", dict(fields, csrf="bad")).status_code == 403
    assert post(client, "/policy/apply", fields).status_code == 303
    assert ui.operator_policy.current()[1]["warnings"] == {"hermes": 2.5}
    assert post(client, "/policy/apply", fields).status_code == 400
    assert post(client, "/policy/apply", dict(csrf=csrf, action="rollback", base=1, restore=0)).status_code == 303
    assert ui.operator_policy.current()[1]["warnings"] == {}


def test_nav_follows_gui_spec_and_dashboard_attention(console):
    _, client, _, _ = console
    sign_in(client)
    home = client.get("/").text
    assert home.index("<nav") < home.index("<h1>")  # nav lives in the header, above the title
    for label in ("Dashboard", "Providers", "Models", "Clients", "Rules", "Observability", "Changes", "Backup", "Settings", "Capabilities"):
        assert f">{label}</a>" in home
    assert "Needs attention" in home and "Routes enabled" in home


def test_status_strip_shows_gateway_health(console, monkeypatch):
    mod, client, _, _ = console
    sign_in(client)
    health = {"status": "ok", "version": "9.9.9", "registry_models": 7, "clients": ["a"],
              "alert_chain": {"status": "ok", "seconds_since_poll": 120},
              "emergency_paid_lane_switch": {"enabled": True, "warn_only": True, "tripped": False},
              "breaker": {"enforced": False, "resting_entries": 2}, "sensitivity_log_only": True}
    monkeypatch.setattr(mod, "fetch_health", lambda: mod.HEALTH.update(at=__import__("time").monotonic(), data=health))
    mod.HEALTH["at"] = 0
    text = client.get("/").text
    assert "Gateway 9.9.9" in text and "2 min ago" in text and "warning only" in text and "never block a request" in text
    monkeypatch.setattr(mod, "fetch_health", lambda: mod.HEALTH.update(at=__import__("time").monotonic(), data=None))
    mod.HEALTH["at"] = 0
    assert "Gateway unreachable" in client.get("/models").text


def test_planned_sections_and_rules_labels(console):
    _, client, _, _ = console
    sign_in(client)
    for path in ("/backup", "/capabilities"):
        reply = client.get(path)
        assert reply.status_code == 200 and "Planned." in reply.text
    rules = client.get("/policy").text
    assert "Locked constraints" in rules and "alert only" in rules


def test_long_tables_page_and_pricing_cards(console):
    _, client, _, _ = console
    sign_in(client)
    first = client.get("/models").text
    assert "Page 1 of" in first and first.count("<tr>") <= 52
    second = client.get("/models?p=2").text
    assert "Page 2 of" in second and "Previous" in second
    assert "class=cards" in client.get("/pricing").text


def test_policy_empty_states(console):
    _, client, _, _ = console
    sign_in(client)
    text = client.get("/policy").text
    assert "No cost warnings set yet" in text or "<td>" in text


def test_openrouter_catalog_reports_registry_status_and_filters(tmp_path, monkeypatch):
    monkeypatch.setenv("UI_DATA", str(tmp_path))
    (tmp_path / "initial-password").write_text(PASSWORD)
    sys.modules.pop("router_ui", None)
    import router_ui as ui

    client = TestClient(ui.app, base_url=ORIGIN)
    monkeypatch.setattr(ui, 'inventory', lambda name: [
        {'provider': 'openrouter', 'model': 'author/enabled', 'id': 'openrouter/enabled'},
        {'provider': 'openrouter', 'model': 'author/disabled', 'id': 'openrouter/disabled',
         'enabled': False},
    ])
    cards = {name: {'name': '<Model>', 'pricing': {'prompt': '0.000000021', 'completion': '-1'},
                    'supported_parameters': ['tools']}
             for name in ('author/enabled', 'author/disabled', 'author/catalog')}
    monkeypatch.setattr(ui, 'fetch_openrouter_catalog', lambda: cards)

    assert client.get('/catalog?provider=openrouter', follow_redirects=False).status_code == 303
    assert post(client, "/login", {"username": "jordan", "password": PASSWORD}).status_code == 303
    response = client.get('/catalog?provider=openrouter')
    assert response.status_code == 200
    for value in ('3 public listings', 'Enabled', 'Disabled', 'Catalog only', '0.021', '&lt;Model&gt;'):
        assert value in response.text
    filtered = client.get('/catalog?provider=openrouter&q=AUTHOR%2FDISABLED')
    assert 'Showing 1' in filtered.text
    assert 'author/catalog' not in filtered.text

    def unavailable():
        raise OSError('provider unavailable')

    monkeypatch.setattr(ui, 'fetch_openrouter_catalog', unavailable)
    ui.openrouter_catalog_cache['until'] = 0
    assert 'Showing the last successful listing' in client.get('/catalog?provider=openrouter').text
    ui.openrouter_catalog_cache.clear()
    assert client.get('/catalog?provider=openrouter').status_code == 503
