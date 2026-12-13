"""Gateway side of console client management: disable, rotation overlap,
last-used, admin test-as-client. Routing rules are untouched."""

from __future__ import annotations

import hashlib
import time

from conftest import RAW_KEYS, auth, chat_body
from clients import ClientPolicy, ClientStore, sha256_hex, load_clients


def _store(**overrides):
    base = dict(id="a", key_sha256=sha256_hex("key-a"))
    base.update(overrides)
    return ClientStore(clients={"a": ClientPolicy(**base)})


def test_disabled_client_cannot_authenticate():
    assert _store().authenticate("key-a").id == "a"
    assert _store(disabled=True).authenticate("key-a") is None


def test_previous_key_works_only_during_overlap():
    old = sha256_hex("old-key")
    live = _store(previous_key_sha256=old, previous_key_expires_at=time.time() + 60)
    assert live.authenticate("old-key").id == "a" and live.authenticate("key-a").id == "a"
    expired = _store(previous_key_sha256=old, previous_key_expires_at=time.time() - 1)
    assert expired.authenticate("old-key") is None
    assert expired.authenticate("key-a").id == "a"


def test_disabled_client_rejected_over_http(client, app, tmp_path):
    assert client.post("/v1/shadow", json=chat_body("hi"), headers=auth("hermes")).status_code == 200
    app.state.clients.clients["hermes"].disabled = True
    assert client.post("/v1/shadow", json=chat_body("hi"), headers=auth("hermes")).status_code == 401


def test_admin_clients_requires_admin_and_hides_hashes(client):
    assert client.get("/admin/clients", headers=auth("hermes")).status_code == 401
    r = client.get("/admin/clients", headers=auth("admin"))
    assert r.status_code == 200
    body = r.json()["clients"]
    assert set(body) >= {"hermes", "openclaw", "n8n"}
    assert "key_sha256" not in r.text and hashlib.sha256(b"hermes-test-key").hexdigest() not in r.text


def test_last_used_follows_real_requests(client):
    before = client.get("/admin/clients", headers=auth("admin")).json()["clients"]["hermes"]
    assert before["last_used_at"] is None
    assert client.post("/v1/chat/completions", json=chat_body("hello there"),
                       headers=auth("hermes")).status_code == 200
    after = client.get("/admin/clients", headers=auth("admin")).json()["clients"]
    assert after["hermes"]["last_used_at"] is not None
    assert after["n8n"]["last_used_at"] is None


def test_admin_can_shadow_as_client_without_its_key(client):
    r = client.post("/v1/shadow", json=chat_body("hello"),
                    headers={**auth("admin"), "X-Sovereign-As-Client": "hermes"})
    assert r.status_code == 200 and r.json()["client"] == "hermes"
    assert client.get("/admin/clients", headers=auth("admin")).json()["clients"]["hermes"]["last_used_at"] is None


def test_as_client_header_needs_admin_and_a_known_client(client):
    assert client.post("/v1/shadow", json=chat_body("hi"),
                       headers={"X-Sovereign-As-Client": "hermes"}).status_code == 401
    assert client.post("/v1/shadow", json=chat_body("hi"),
                       headers={**auth("hermes"), "X-Sovereign-As-Client": "openclaw"}
                       ).json()["client"] == "hermes"
    assert client.post("/v1/shadow", json=chat_body("hi"),
                       headers={**auth("admin"), "X-Sovereign-As-Client": "nobody"}).status_code == 404


# ----------------------------------------------------------------------
# the real gateway reading what the real clientwriter wrote
# ----------------------------------------------------------------------
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "console" / "src"))
import clientwriter  # noqa: E402


def test_gateway_reads_writer_output(monkeypatch, tmp_path, client, app):
    clients_file = next(tmp_path.rglob("clients.json"))
    clients_file.chmod(0o644)
    original = json.loads(clients_file.read_text())
    original["comment"] = "keep me"
    original["clients"][1]["premium_monthly_alert_usd"] = 20.0
    original["clients"][1]["unknown_future_field"] = {"x": 1}
    original["clients"][0]["excluded_models"] = ["unorouter/gemini-3.6-flash"]
    clients_file.write_text(json.dumps(original))
    clients_file.chmod(0o644)

    monkeypatch.setattr(clientwriter, "CLIENTS_FILE", clients_file)
    monkeypatch.setattr(clientwriter, "REVISIONS", tmp_path / "revisions")

    def via_app(method, path, key, body=None, headers=None):
        r = client.request(method, path, json=body,
                           headers={"Authorization": f"Bearer {key}", **(headers or {})})
        return (True, r.json()) if r.status_code == 200 else (False, f"router_http_{r.status_code}")

    monkeypatch.setattr(clientwriter, "gateway", via_app)
    admin = RAW_KEYS["admin"]

    made = clientwriter.handle({"op": "create", "id": "pilot", "lanes": ["private-free", "paid"],
                                "daily_target_usd": 2, "admin_key": admin})
    assert made["ok"] and made["reload"] == {"applied": True}
    key = made["key"]
    ask = lambda k: client.post("/v1/shadow", json=chat_body("hi"), headers={"Authorization": f"Bearer {k}"})
    assert ask(key).status_code == 200 and ask(key).json()["client"] == "pilot"

    # mode and untouched data survive the rewrite
    assert stat.S_IMODE(clients_file.stat().st_mode) == 0o644
    after = json.loads(clients_file.read_text())
    assert after["comment"] == "keep me" and after["admin_key_sha256"] == original["admin_key_sha256"]
    openclaw = next(c for c in after["clients"] if c["id"] == "openclaw")
    assert openclaw["premium_monthly_alert_usd"] == 20.0 and openclaw["unknown_future_field"] == {"x": 1}
    assert client.post("/v1/shadow", json=chat_body("hi"), headers=auth("openclaw")).status_code == 200

    # rotation with overlap, then without
    new = clientwriter.handle({"op": "rotate", "id": "pilot", "overlap_minutes": 10, "admin_key": admin})["key"]
    assert ask(new).status_code == 200 and ask(key).status_code == 200
    newest = clientwriter.handle({"op": "rotate", "id": "pilot", "overlap_minutes": 0, "admin_key": admin})["key"]
    assert ask(newest).status_code == 200 and ask(new).status_code == 401 and ask(key).status_code == 401

    # disable, enable, delete
    clientwriter.handle({"op": "disable", "id": "pilot", "admin_key": admin})
    assert ask(newest).status_code == 401
    clientwriter.handle({"op": "enable", "id": "pilot", "admin_key": admin})
    assert ask(newest).status_code == 200
    clientwriter.handle({"op": "delete", "id": "pilot", "confirm": "pilot", "admin_key": admin})
    assert ask(newest).status_code == 401

    # untouched clients and the admin key still work throughout
    assert client.post("/v1/shadow", json=chat_body("hi"), headers=auth("hermes")).status_code == 200
    assert client.get("/admin/clients", headers=auth("admin")).status_code == 200

    # The existing client exclusion survives unrelated writes and reloads.
    assert load_clients(clients_file).get("hermes").excluded_models == ("unorouter/gemini-3.6-flash",)
    assert app.state.clients.get("hermes").excluded_models == ("unorouter/gemini-3.6-flash",)
    excluded = client.post("/v1/shadow", json=chat_body("Synthetic fixture", model="unorouter/gemini-3.6-flash"), headers=auth("hermes"))
    assert excluded.status_code == 403 and "client_model_excluded" in excluded.text

    # the console's test and last-used calls work through the same path
    test = clientwriter.handle({"op": "test", "id": "hermes", "admin_key": admin})
    assert test["ok"] and test["decision"]["client"] == "hermes"
    activity = clientwriter.handle({"op": "activity", "admin_key": admin})
    assert activity["ok"] and "hermes" in activity["activity"]
