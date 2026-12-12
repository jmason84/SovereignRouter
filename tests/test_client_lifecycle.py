"""Gateway side of console client management: disable, rotation overlap,
last-used, admin test-as-client. Routing rules are untouched."""

from __future__ import annotations

import hashlib
import time

from conftest import RAW_KEYS, auth, chat_body
from clients import ClientPolicy, ClientStore, sha256_hex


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
