"""Client-specific hard model exclusions; no real provider calls."""
import json

import pytest

from conftest import auth, chat_body, RAW_KEYS
from clients import load_clients, sha256_hex

MODEL = "groq/gpt-oss-120b"


def test_load_excluded_models(tmp_path):
    p = tmp_path / "clients.json"
    p.write_text(json.dumps({"clients": [
        {"id": "hermes", "key_sha256": sha256_hex(RAW_KEYS["hermes"]),
         "excluded_models": [MODEL]},
        {"id": "n8n", "key_sha256": sha256_hex(RAW_KEYS["n8n"])}
    ]}))
    store = load_clients(p)
    assert store.get("hermes").excluded_models == (MODEL,)
    assert store.get("n8n").excluded_models == ()


@pytest.mark.parametrize("path", ["/v1/shadow", "/v1/chat/completions"])
def test_explicit_pin_cannot_override_exclusion(client, app, path):
    app.state.clients.get("hermes").excluded_models = (MODEL,)
    response = client.post(path, json=chat_body("hello", model=MODEL),
                           headers=auth("hermes"))
    assert response.status_code == 403
    other = client.post(path, json=chat_body("hello", model=MODEL),
                        headers=auth("n8n"))
    assert other.status_code == 200


def test_shadow_auto_excludes_candidate(client, app):
    app.state.clients.get("hermes").excluded_models = (MODEL,)
    response = client.post("/v1/shadow", json=chat_body("hello"),
                           headers=auth("hermes"))
    assert response.status_code == 200
    body = response.json()
    assert all(x["model"] != MODEL for x in body["candidates"])
    assert any(x["model"] == MODEL and x["reason"] == "client_model_excluded"
               for x in body["skipped"])


def test_existing_sticky_binding_cannot_restore_excluded_model(client, app):
    body = chat_body("hello from the regression fixture", model=MODEL)
    first = client.post("/v1/chat/completions", json=body, headers=auth("hermes"))
    assert first.status_code == 200
    assert first.headers["X-Sovereign-Model"] == MODEL
    app.state.clients.get("hermes").excluded_models = (MODEL,)
    body["model"] = "auto"
    second = client.post("/v1/chat/completions", json=body, headers=auth("hermes"))
    assert second.status_code == 200
    assert second.headers["X-Sovereign-Model"] != MODEL


@pytest.mark.parametrize("bad", ["groq/gpt-oss-120b", None, [""], [42], [" model "]])
def test_invalid_exclusion_config_rejected(tmp_path, bad):
    p = tmp_path / "clients.json"
    p.write_text(json.dumps({"clients": [{"id": "hermes",
        "key_sha256": sha256_hex(RAW_KEYS["hermes"]), "excluded_models": bad}]}))
    with pytest.raises(ValueError, match="excluded_models"):
        load_clients(p)


@pytest.mark.parametrize("stream", [False, True])
def test_rejected_pin_with_stream_flag(client, app, stream):
    app.state.clients.get("hermes").excluded_models = (MODEL,)
    r = client.post("/v1/chat/completions", json=chat_body("hello", model=MODEL, stream=stream),
                    headers=auth("hermes"))
    assert r.status_code == 403


INCIDENT_MODEL = "unorouter/gemini-3.6-flash"


@pytest.mark.parametrize("path", ["/v1/shadow", "/v1/chat/completions"])
def test_actual_incident_route_rejected_before_provider_selection(client, app, path):
    assert app.state.registry.get(INCIDENT_MODEL) is not None
    policy = app.state.clients.get("hermes")
    policy.lanes = (*policy.lanes, "public-only-free")
    policy.excluded_models = (INCIDENT_MODEL,)
    response = client.post(path, json=chat_body("Public synthetic fixture", model=INCIDENT_MODEL),
                           headers=auth("hermes"))
    assert response.status_code == 403
    assert "client_model_excluded" in response.text


def test_all_models_excluded_even_after_spillway(client, app):
    policy = app.state.clients.get("hermes")
    policy.excluded_models = tuple(e.id for e in app.state.registry.entries)
    response = client.post("/v1/shadow", json=chat_body("Synthetic fixture"),
                           headers=auth("hermes"))
    assert response.status_code == 200
    assert response.json()["candidates"] == []
    assert response.json()["would_route_to"] is None
    other = client.post("/v1/shadow", json=chat_body("Synthetic fixture"),
                        headers=auth("n8n"))
    assert other.status_code == 200
    assert other.json()["candidates"]


def test_incident_route_skipped_on_auto_selection(client, app):
    app.state.clients.get("hermes").excluded_models = (INCIDENT_MODEL,)
    response = client.post("/v1/shadow", json=chat_body("Synthetic fixture"),
                           headers=auth("hermes"))
    assert response.status_code == 200
    body = response.json()
    assert any(x["model"] == INCIDENT_MODEL and x["reason"] == "client_model_excluded"
               for x in body["skipped"])
    assert all(x["model"] != INCIDENT_MODEL for x in body["candidates"])
