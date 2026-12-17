"""v0.15.2 — zero-eligible sensitive turns + honest errors +
deepinfra sensitive clearance (owner orders 2026-12-16).

The Dec 15–16 incident: Hermes sensitive + long-context turns over
~92k tokens 429'd with "all candidate models are rate-limited or
unavailable" while nothing was rate-limited and nothing was even
attempted. Two mechanisms, both proven from the skip ledger:

  * Hermes sends a model string that is neither a router alias nor a
    registry id. Normal selection already treats that as
    auto-selection, but the spillway/step-up gate required
    ``alias is not None``, so the paid spillway never engaged for
    those turns (40 hermes 429s, zero ``paid_spillway_pass`` rows).
    Unknown-model auto-selection now spills exactly like alias
    auto-selection; explicit pins and explicit premium still never
    spill.
  * When selection (spillway included) yields zero candidates for
    eligibility reasons — sensitivity wall, context fit, quality
    floor, disabled/excluded entries — the error now says so
    (503 ``no_eligible_model``) instead of claiming a rate limit.
    Genuine rate-limit exhaustion keeps 429 ``rate_limited`` +
    Retry-After.

Plus the owner's F-15 decision of 2026-12-16: deepinfra is cleared
as a sensitive provider fleet-wide (production clients.json). A
sensitive serve on a cleared provider is inside the wall — it must
not raise ``sensitive_no_cleared_provider``; an uncleared paid
spillway serve still does.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from conftest import RAW_KEYS, _sha, auth, chat_body, registry_variant  # noqa: E402
from gateway import GatewayConfig, create_app  # noqa: E402
from test_paid_spillway import (  # noqa: E402
    BIG_SENSITIVE_TEXT, SENSITIVE_TEXT, _ok_handler, _registry_below_l4)

SRC = Path(__file__).resolve().parent.parent / "src"
L4 = {"X-Sovereign-Level": "4"}
SPILLWAY = "free_exhausted_paid_fallthrough"
# Neither an alias (auto/cheap/code/strong/long/premium) nor a
# registry id — the shape Hermes' model string takes in production.
UNKNOWN_MODEL = "custom/auto"


def _alerts(app, kind):
    return [a for a in app.state.store.alerts_since(time.time() - 3600)
            if a["kind"] == kind]


def _last_record(app):
    return app.state.telemetry.recent(0)[-1]


def _build_app(tmp_path, *, cleared=(), lanes=("private-free", "paid"),
               registry_path=None):
    clients_file = tmp_path / "clients.json"
    clients_file.write_text(json.dumps({
        "admin_key_sha256": _sha(RAW_KEYS["admin"]),
        "clients": [
            {"id": "hermes", "key_sha256": _sha(RAW_KEYS["hermes"]),
             "lanes": list(lanes), "premium_allowed": False,
             "daily_target_usd": 1.0,
             "sensitive_cleared_providers": list(cleared)},
        ],
    }))
    calls: list[dict] = []

    def transport_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        return _ok_handler(body["model"], body, len(calls))

    cfg = GatewayConfig(
        state_dir=tmp_path / "state",
        clients_path=clients_file,
        registry_path=registry_path or SRC / "registry.json",
        provider_keys={"groq": "fake", "openrouter": "fake",
                       "deepinfra": "fake", "ollama": "fake",
                       "openai": "fake", "deepseek": "fake", "zai": "fake"},
    )
    app = create_app(cfg, upstream_transport=httpx.MockTransport(transport_handler))
    return app, calls


# ----------------------------------------------------------------------
# unknown-model auto-selection spills like alias auto-selection
# ----------------------------------------------------------------------
def test_unknown_model_zero_eligible_sensitive_spills(tmp_path):
    # Same triage signature as test_paid_spillway (free TPM-walled),
    # but the model string is unknown to the router — the production
    # Hermes shape. Before v0.15.2 this hard-failed 429 with no
    # spillway pass; now it spills to cheapest paid, F-15 alert and
    # all (deepinfra not cleared for this client).
    app, calls = _build_app(
        tmp_path, registry_path=registry_variant(tmp_path, groq_tpm=8000))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == "deepinfra/gpt-oss-120b"
    assert r.headers["X-Sovereign-Lane"] == "paid"
    rec = _last_record(app)
    assert rec.escalation_reasons == [SPILLWAY]
    assert {"model": "-", "reason": "paid_spillway_pass"} in rec.skipped
    alerts = _alerts(app, "sensitive_no_cleared_provider")
    assert len(alerts) == 1
    assert "SERVED on the paid lane" in alerts[0]["message"]


def test_unknown_model_shadow_predicts_spillway(tmp_path):
    app, _ = _build_app(
        tmp_path, registry_path=registry_variant(tmp_path, groq_tpm=8000))
    with TestClient(app) as client:
        r = client.post("/v1/shadow",
                        json=chat_body(BIG_SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    body = r.json()
    assert body["would_route_to"]["model"] == "deepinfra/gpt-oss-120b"
    assert {"model": "-", "reason": "paid_spillway_pass"} in body["skipped"]


def test_explicit_pin_still_never_spills(tmp_path):
    # A pin to a walled entry keeps its semantics: no spillway pass
    # rescues it. With every other model below the L4 floor the turn
    # refuses — honestly (see below), never via a paid spill.
    reg = _registry_below_l4(tmp_path, premium_quality=3)
    app, calls = _build_app(tmp_path, registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(SENSITIVE_TEXT,
                                       model="deepinfra/deepseek-v4-flash"),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 503
    assert calls == []
    rec = _last_record(app)
    assert not any(s["reason"] == "paid_spillway_pass" for s in rec.skipped)


# ----------------------------------------------------------------------
# honest zero-eligible error; genuine rate limits keep 429
# ----------------------------------------------------------------------
def test_zero_eligible_error_is_honest_not_rate_limited(tmp_path):
    # Truly nothing in the registry can serve (every entry disabled;
    # below-floor models now serve via the quality final rung, see
    # cascade tests below): nothing is rate-limited, nothing is
    # attempted. The error must name the eligibility condition.
    data = json.loads((SRC / "registry.json").read_text())
    all_ids = tuple(m["id"] for m in data["models"])
    app, calls = _build_app(
        tmp_path, registry_path=registry_variant(tmp_path, disable=all_ids))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(SENSITIVE_TEXT),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 503
    assert calls == []
    error = r.json()["error"]
    assert error["code"] == "no_eligible_model"
    assert "rate-limited" not in error["message"].split(";")[0] or \
        "nothing was rate-limited" in error["message"]
    assert "no eligible model" in error["message"]
    assert "Retry-After" not in r.headers
    rec = _last_record(app)
    assert rec.status == 503
    # The F-15 outcome alert still fires for a sensitive
    # zero-candidate request.
    alerts = _alerts(app, "sensitive_no_cleared_provider")
    assert len(alerts) == 1
    assert "NO candidate" in alerts[0]["message"]


def test_rate_limit_exhaustion_keeps_429(tmp_path):
    # Free bench TPM-walled and every paid/premium entry disabled:
    # the binding constraint really is a rate limit, so the spec
    # 429 + Retry-After contract stands.
    data = json.loads((SRC / "registry.json").read_text())
    paid_ids = tuple(m["id"] for m in data["models"]
                     if m["lane"] in ("paid", "premium"))
    app, calls = _build_app(
        tmp_path,
        registry_path=registry_variant(tmp_path, groq_tpm=8000,
                                       disable=paid_ids))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 429
    assert r.headers.get("Retry-After") == "60"
    assert r.json()["error"]["code"] == "rate_limited"
    assert calls == []


# ----------------------------------------------------------------------
# deepinfra cleared (owner F-15 decision 2026-12-16)
# ----------------------------------------------------------------------
def test_cleared_deepinfra_serves_sensitive_without_f15_alert(tmp_path):
    # Cleared provider: deepinfra paid candidates are eligible in
    # NORMAL selection for sensitive turns (free still first — here
    # free is TPM-walled), and the serve is inside the wall, so no
    # sensitive_no_cleared_provider alert.
    app, calls = _build_app(
        tmp_path, cleared=("deepinfra",),
        registry_path=registry_variant(tmp_path, groq_tpm=8000))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == "deepinfra/gpt-oss-120b"
    assert r.headers["X-Sovereign-Lane"] == "paid"
    rec = _last_record(app)
    assert rec.data_class == "sensitive"
    # Served by cleared-provider eligibility, not the spillway.
    assert SPILLWAY not in rec.escalation_reasons
    assert not any(s["reason"] == "paid_spillway_pass" for s in rec.skipped)
    assert _alerts(app, "sensitive_no_cleared_provider") == []


def test_cleared_provider_spillway_serve_raises_no_f15_alert(tmp_path):
    # Client lanes exclude paid, so even cleared deepinfra is only
    # reachable via the spillway pass. The serve is still inside
    # the wall (provider cleared) — no F-15 alert.
    app, calls = _build_app(
        tmp_path, cleared=("deepinfra",), lanes=("private-free",),
        registry_path=registry_variant(tmp_path, groq_tpm=8000))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == "deepinfra/gpt-oss-120b"
    rec = _last_record(app)
    assert rec.escalation_reasons == [SPILLWAY]
    assert _alerts(app, "sensitive_no_cleared_provider") == []


def test_cleared_deepinfra_does_not_unclear_other_providers(tmp_path):
    # Clearing deepinfra must not relax the wall for anyone else:
    # with deepinfra disabled, the sensitive spillway serve lands on
    # an uncleared provider and the F-15 alert still fires.
    app, calls = _build_app(
        tmp_path, cleared=("deepinfra",),
        registry_path=registry_variant(
            tmp_path, groq_tpm=8000,
            disable=("deepinfra/gpt-oss-120b", "deepinfra/deepseek-v4-flash",
                     "deepinfra/deepseek-v4-flash-0731")))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert not r.headers["X-Sovereign-Model"].startswith("deepinfra/")
    alerts = _alerts(app, "sensitive_no_cleared_provider")
    assert len(alerts) == 1


# ----------------------------------------------------------------------
# never-dead-end cascade (owner ruling 2026-12-16)
# ----------------------------------------------------------------------
def test_cheap_ineligible_premium_serves_hermes(tmp_path):
    # Free and cheap all below the L4 floor; premium meets it.
    # Premium opens as last resort for hermes (premium_not_allowed
    # in normal selection) rather than dead-ending the turn.
    reg = _registry_below_l4(tmp_path, premium_quality=5)
    app, calls = _build_app(tmp_path, registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Lane"] == "premium"
    rec = _last_record(app)
    assert rec.escalation_reasons == [SPILLWAY]


def test_quality_floor_relaxed_final_rung_serves_best_available(tmp_path):
    # Every model below the L4 floor, premium included: the cascade
    # serves the best available quality instead of hard-failing.
    reg = _registry_below_l4(tmp_path, premium_quality=3)
    app, calls = _build_app(tmp_path, registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert len(calls) == 1
    rec = _last_record(app)
    assert rec.escalation_reasons == [SPILLWAY]
    assert {"model": "-", "reason": "quality_floor_relaxed_last_resort"} \
        in rec.skipped


def test_congestion_cascade_reaches_premium_after_cheap_fails(tmp_path):
    # Free and cheap all fail upstream; premium succeeds. Premium is
    # attempted only after cheaper rungs, inside the depth cap.
    def handler(model, body, n):
        entry = next((e for e in app.state.registry.entries
                      if e.model == model), None)
        if entry is not None and entry.lane == "premium":
            return _ok_handler(model, body, n)
        return httpx.Response(429, json={"error": {"message": "congested"}})

    clients_file = tmp_path / "clients.json"
    clients_file.write_text(json.dumps({
        "admin_key_sha256": _sha(RAW_KEYS["admin"]),
        "clients": [{"id": "hermes", "key_sha256": _sha(RAW_KEYS["hermes"]),
                     "lanes": ["private-free", "paid", "public-only-free"],
                     "premium_allowed": False, "daily_target_usd": 1.0,
                     "sensitive_cleared_providers": ["deepinfra"]}],
    }))
    calls: list[dict] = []

    def transport_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        return handler(body["model"], body, len(calls))

    cfg = GatewayConfig(
        state_dir=tmp_path / "state", clients_path=clients_file,
        registry_path=SRC / "registry.json",
        provider_keys={"groq": "fake", "openrouter": "fake",
                       "deepinfra": "fake", "ollama": "fake",
                       "openai": "fake", "deepseek": "fake", "zai": "fake"})
    app = create_app(cfg, upstream_transport=httpx.MockTransport(transport_handler))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body("restart the nginx container and "
                                       "report the service status"),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200, r.text
    assert r.headers["X-Sovereign-Lane"] == "premium"
    lanes = []
    for c in calls:
        entry = next((e for e in app.state.registry.entries
                      if e.model == c["model"]), None)
        lanes.append(entry.lane if entry else "?")
    assert lanes[-1] == "premium"
    assert "paid" in lanes[:-1]  # cheap attempted before premium
    assert len(calls) <= 7  # depth cap + one final-rung extension


def test_sensitive_excluded_only_fit_serves_with_alert(tmp_path):
    # Absolute last resort (owner ruling 2026-12-16: "Serve it —
    # getting the job done wins, alert me"): the only enabled model
    # is sensitivity-excluded. It serves, and the alert names it.
    data = json.loads((SRC / "registry.json").read_text())
    keep = "openrouter/deepseek-v4-flash"
    disable = tuple(m["id"] for m in data["models"] if m["id"] != keep)
    app, calls = _build_app(
        tmp_path, registry_path=registry_variant(tmp_path, disable=disable))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == keep
    rec = _last_record(app)
    assert {"model": keep, "reason": "sensitive_excluded_last_resort"} \
        in rec.skipped
    alerts = _alerts(app, "sensitive_excluded_last_resort_serve")
    assert len(alerts) == 1
    assert keep in alerts[0]["message"]
    assert "openrouter" in alerts[0]["message"]
    assert "zero eligible" in alerts[0]["message"]
    # The F-15 uncleared alert does not double-fire for this serve.
    assert _alerts(app, "sensitive_no_cleared_provider") == []


def test_sensitive_in_policy_fit_never_touches_excluded(tmp_path):
    # Any in-policy fit at all: excluded models are never attempted
    # and no last-resort alert fires. (Triage signature: free
    # TPM-walled, spillway serves uncleared deepinfra.)
    app, calls = _build_app(
        tmp_path, registry_path=registry_variant(tmp_path, groq_tpm=8000))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body(BIG_SENSITIVE_TEXT, model=UNKNOWN_MODEL),
                        headers={**auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == "deepinfra/gpt-oss-120b"
    assert len(calls) == 1
    assert _alerts(app, "sensitive_excluded_last_resort_serve") == []
