"""Console client management: creation, one-time key, rotate, disable, test.

Uses the real clientwriter on a Unix socket and a temp clients.json. The
gateway is replaced by a stub, so no router or provider is ever called."""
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
sys.path.insert(0, str(ROOT / "src"))
import clientwriter  # noqa: E402
import keywriter  # noqa: E402
from clients import load_clients, sha256_hex  # noqa: E402

ORIGIN = "https://router.launchcollective.org"
PASSWORD = "initial-test-password"
ADMIN = "test-admin-key-123456"


@pytest.fixture
def stack(monkeypatch, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "initial-password").write_text(PASSWORD)
    clients_file = tmp_path / "clients.json"
    clients_file.write_text(json.dumps({"admin_key_sha256": sha256_hex(ADMIN), "clients": [
        {"id": "hermes", "key_sha256": sha256_hex("hermes-old"), "lanes": ["private-free", "paid"],
         "premium_allowed": False, "daily_target_usd": 1.25}]}))
    clients_file.chmod(0o640)
    short = tempfile.mkdtemp(prefix="cw", dir="/tmp")
    sock = os.path.join(short, "c.sock")
    calls = []
    monkeypatch.setattr(clientwriter, "CLIENTS_FILE", clients_file)
    monkeypatch.setattr(clientwriter, "REVISIONS", tmp_path / "revisions")
    monkeypatch.setattr(clientwriter, "ADMIN_KEY_FILE", "")

    def fake_gateway(method, path, key, body=None, headers=None):
        calls.append((method, path, key, headers))
        if key != ADMIN:
            return False, "admin_key_rejected"
        if path == "/admin/reload":
            return True, {"reloaded": True}
        if path == "/admin/clients":
            return True, {"clients": {"hermes": {"last_used_at": 1_800_000_000, "spent_today_usd": 0.5,
                                                  "daily_target_usd": 1.25, "disabled": False}}}
        return True, {"client": (headers or {}).get("X-Sovereign-As-Client"), "level": 2,
                      "task_class": "chat", "data_class": "internal", "candidates": [{}],
                      "would_route_to": {"model": "m1", "provider": "groq", "lane": "private-free"}}

    monkeypatch.setattr(clientwriter, "gateway", fake_gateway)
    server = socketserver.UnixStreamServer(sock, clientwriter.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("UI_DATA", str(data))
    monkeypatch.setenv("CLIENT_SOCKET", sock)
    monkeypatch.setenv("KEY_SOCKET", sock)
    monkeypatch.setenv("KEEPER_DATA", str(data))
    monkeypatch.setenv("KEEPER_APPROVALS", str(data / "approvals.json"))
    sys.modules.pop("router_ui", None)
    import router_ui
    registry = json.loads((ROOT / "src" / "registry.json").read_text())
    monkeypatch.setattr(router_ui, "inventory", lambda name: registry["models"])
    with TestClient(router_ui.app, base_url=ORIGIN) as client:
        assert post(client, "/login", {"username": "jordan", "password": PASSWORD}).status_code == 303
        csrf = re.search('name=csrf value="([^"]+)', client.get("/").text)[1]
        yield client, csrf, clients_file, calls, tmp_path
    server.shutdown()
    server.server_close()


def post(client, path, fields, origin=ORIGIN):
    return client.post(path, data=fields, headers={"origin": origin}, follow_redirects=False)


def create(client, csrf, **extra):
    fields = {"csrf": csrf, "id": "pilot", "lane_private-free": "1", "lane_paid": "1",
              "daily_target_usd": "2.5", **extra}
    return post(client, "/clients/create", fields)


def shown_key(response):
    return re.search(r"sr-[A-Za-z0-9_-]{43}", response.text)[0]


def test_anonymous_cannot_manage_clients(stack):
    _, _, clients_file, _, _ = stack
    with TestClient(sys.modules["router_ui"].app, base_url=ORIGIN) as anon:
        for path in ("/clients/new", "/clients/hermes"):
            assert anon.get(path, follow_redirects=False).status_code == 303
        for path in ("/clients/create", "/clients/hermes/rotate", "/clients/hermes/disable",
                     "/clients/hermes/delete", "/clients/hermes/test"):
            assert post(anon, path, {"id": "x"}).status_code == 303
    assert len(json.loads(clients_file.read_text())["clients"]) == 1


def test_create_shows_key_once_and_stores_only_hash(stack):
    client, csrf, clients_file, _, _ = stack
    response = create(client, csrf)
    assert response.status_code == 200
    key = shown_key(response)
    assert "Copy this key now" in response.text and "curl" in response.text
    assert f"OPENAI_API_KEY={key}" in response.text
    stored = json.loads(clients_file.read_text())
    entry = next(c for c in stored["clients"] if c["id"] == "pilot")
    assert entry["key_sha256"] == sha256_hex(key) and key not in clients_file.read_text()
    assert entry["lanes"] == ["private-free", "paid"] and entry["sensitive_cleared_providers"] == []
    assert stored["admin_key_sha256"] == sha256_hex(ADMIN)
    assert stat.S_IMODE(clients_file.stat().st_mode) == 0o640  # gateway can still read it
    for page in (client.get("/clients"), client.get("/clients/pilot")):
        assert key not in page.text and sha256_hex(key)[:8] in page.text
    assert load_clients(clients_file).authenticate(key).id == "pilot"


def test_create_validation(stack):
    client, csrf, clients_file, _, _ = stack
    assert create(client, csrf, id="Bad Id").status_code == 400
    assert create(client, csrf, id="hermes").status_code == 400
    assert create(client, csrf, daily_target_usd="abc").status_code == 400
    assert create(client, csrf, cleared="notaprovider").status_code == 400
    assert post(client, "/clients/create", {"csrf": csrf, "id": "nolanes", "daily_target_usd": "1"}).status_code == 400
    assert len(json.loads(clients_file.read_text())["clients"]) == 1
    assert post(client, "/clients/create", {"id": "x"}, origin="https://evil.example").status_code == 403


def test_create_rejects_missing_csrf(stack):
    client, _, clients_file, _, _ = stack
    assert create(client, "wrong").status_code == 403
    assert len(json.loads(clients_file.read_text())["clients"]) == 1


def test_rotate_replaces_key_and_overlap_keeps_old_working(stack):
    client, csrf, clients_file, _, _ = stack
    old = shown_key(create(client, csrf))
    new = shown_key(post(client, "/clients/pilot/rotate", {"csrf": csrf, "overlap_minutes": "30"}))
    assert new != old
    store = load_clients(clients_file)
    assert store.authenticate(new).id == "pilot" and store.authenticate(old).id == "pilot"
    newest = shown_key(post(client, "/clients/pilot/rotate", {"csrf": csrf, "overlap_minutes": "0"}))
    store = load_clients(clients_file)
    assert store.authenticate(newest).id == "pilot"
    assert store.authenticate(new) is None and store.authenticate(old) is None


def test_rotate_rejects_bad_overlap(stack):
    client, csrf, _, _, _ = stack
    assert post(client, "/clients/hermes/rotate", {"csrf": csrf, "overlap_minutes": "-5"}).status_code == 400
    assert post(client, "/clients/hermes/rotate", {"csrf": csrf, "overlap_minutes": "99999999"}).status_code == 400
    assert post(client, "/clients/ghost/rotate", {"csrf": csrf}).status_code == 400


def test_disable_enable_delete(stack):
    client, csrf, clients_file, _, _ = stack
    key = shown_key(create(client, csrf))
    assert post(client, "/clients/pilot/disable", {"csrf": csrf}).status_code == 200
    assert load_clients(clients_file).authenticate(key) is None
    assert "Disabled" in client.get("/clients").text
    post(client, "/clients/pilot/enable", {"csrf": csrf})
    assert load_clients(clients_file).authenticate(key).id == "pilot"
    assert post(client, "/clients/pilot/delete", {"csrf": csrf, "confirm": "nope"}).status_code == 400
    assert post(client, "/clients/pilot/delete", {"csrf": csrf, "confirm": "pilot"}).status_code == 200
    assert [c["id"] for c in json.loads(clients_file.read_text())["clients"]] == ["hermes"]


def test_every_change_keeps_a_revision(stack):
    client, csrf, _, _, tmp_path = stack
    create(client, csrf)
    post(client, "/clients/pilot/disable", {"csrf": csrf})
    revisions = sorted((tmp_path / "revisions").glob("*.json"))
    assert len(revisions) == 2
    assert [c["id"] for c in json.loads(revisions[0].read_text())["clients"]] == ["hermes"]


def test_admin_key_applies_change_and_is_never_echoed(stack):
    client, csrf, _, calls, _ = stack
    response = create(client, csrf, admin_key=ADMIN)
    assert "change is live" in response.text and ADMIN not in response.text
    assert calls[-1][:2] == ("POST", "/admin/reload")
    without = create(client, csrf, id="second")
    assert "takes effect when the router reloads" in without.text


def test_wrong_admin_key_still_saves_and_says_so(stack):
    client, csrf, clients_file, _, _ = stack
    response = create(client, csrf, admin_key="wrong-admin-key-000")
    assert response.status_code == 200 and "rejected the admin key" in response.text
    assert any(c["id"] == "pilot" for c in json.loads(clients_file.read_text())["clients"])


def test_test_button_asks_gateway_as_client_without_client_key(stack):
    client, csrf, _, calls, _ = stack
    response = post(client, "/clients/hermes/test", {"csrf": csrf, "admin_key": ADMIN})
    assert response.status_code == 200 and "m1" in response.text and "No model was called" in response.text
    method, path, key, headers = calls[-1]
    assert (method, path, key, headers) == ("POST", "/v1/shadow", ADMIN, {"X-Sovereign-As-Client": "hermes"})
    assert post(client, "/clients/hermes/test", {"csrf": csrf}).status_code == 400
    assert post(client, "/clients/hermes/test", {"csrf": csrf, "admin_key": "wrong-admin-key-000"}).status_code == 400


def test_last_used_shown_with_admin_key(stack):
    client, csrf, _, _, _ = stack
    response = post(client, "/clients/hermes/activity", {"csrf": csrf, "admin_key": ADMIN})
    assert "last request: 2027-" in response.text or "last request: 2026-" in response.text
    assert "$0.5000" in response.text


def test_detail_page_never_contains_hashes(stack):
    client, _, _, _, _ = stack
    page = client.get("/clients/hermes").text
    assert sha256_hex("hermes-old") not in page and "Rotate key" in page and "Test this client" in page
    assert client.get("/clients/ghost").status_code == 404


def test_clients_page_falls_back_read_only_when_writer_is_down(stack, monkeypatch):
    client, _, _, _, _ = stack
    monkeypatch.setenv("CLIENT_SOCKET", "/nonexistent")
    monkeypatch.setattr(sys.modules["router_ui"], "CLIENT_SOCKET", "/nonexistent")
    monkeypatch.setattr(sys.modules["router_ui"], "inventory",
                        lambda name: [{"id": "hermes", "lanes": ["paid"]}] if name == "clients" else [])
    assert "read-only" in client.get("/clients").text
