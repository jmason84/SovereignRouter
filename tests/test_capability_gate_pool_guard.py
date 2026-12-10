"""Capability gate (images) and the free-pool guard.

* A request that carries images may only be served by an entry that
  declares supports_vision, however cheap or free the others are.
* A batch client steps aside from a shared free pool only while that
  pool is under pressure; interactive clients are never held back; the
  default mode (shadow) changes no routing.
"""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import auth, chat_body  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402

import poolguard
from clients import load_clients
from poolguard import PoolGuard
from quota import AttemptEvent, QuotaStore

IMG = {"role": "user", "content": [
    {"type": "text", "text": "what is in this picture?"},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}


def _ok(model, body, n):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                  "total_tokens": 12}})


def _shadow(client, who, body):
    r = client.post("/v1/shadow", json=body, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------
# vision gate
# ----------------------------------------------------------------------
def test_image_request_only_reaches_vision_entries(tmp_path):
    app, calls = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "messages": [IMG]},
                        headers=auth("hermes"))
    entries = {e.id: e for e in app.state.registry.entries}
    if r.status_code == 200:
        served = r.headers["X-Sovereign-Model"]
        assert entries[served].supports_vision, served
        assert all(entries[c["model"]].supports_vision
                   for c in calls if c["model"] in entries) or calls
    else:
        # no keyed vision entry in this fixture is also a valid, explicit outcome
        assert r.status_code in (413, 429, 502, 503)
    assert not any(not entries[c["model"]].supports_vision
                   for c in calls if c["model"] in entries)


def test_image_request_candidates_are_capable_and_cost_ordered(tmp_path):
    """Deterministic version of the rule: every candidate for an image
    request can see images, and none is ranked behind a pricier paid
    candidate of the same lane (free first, else cheapest capable)."""
    app, _ = build_recording_app(tmp_path, _ok)
    entries = {e.id: e for e in app.state.registry.entries}
    with TestClient(app) as client:
        r = _shadow(client, "hermes", {"model": "auto", "messages": [IMG]})
    cands = r["candidates"]
    assert cands, "fixture should leave at least one vision candidate"
    assert all(entries[c["model"]].supports_vision for c in cands)
    lanes = [c["lane"] for c in cands]
    free = [i for i, l in enumerate(lanes) if l not in ("paid", "premium")]
    paid = [i for i, l in enumerate(lanes) if l == "paid"]
    if free and paid:
        assert max(free) < min(paid)
    costs = [c["estimated_cost_usd"] for c in cands if c["lane"] == "paid"]
    assert costs == sorted(costs)
    assert r["would_route_to"]["model"] == cands[0]["model"]


def test_vision_skip_reason_and_gate_off(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        on = _shadow(client, "hermes", {"model": "auto", "messages": [IMG]})
        app.state.cfg.vision_gate = False
        off = _shadow(client, "hermes", {"model": "auto", "messages": [IMG]})
    assert any(s["reason"] == "vision_unsupported" for s in on["skipped"])
    assert not any(s["reason"] == "vision_unsupported" for s in off["skipped"])


def test_text_request_unaffected_by_vision_gate(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        r = _shadow(client, "hermes", chat_body("summarise this paragraph"))
    assert not any(s["reason"] == "vision_unsupported" for s in r["skipped"])


# ----------------------------------------------------------------------
# pool guard (unit)
# ----------------------------------------------------------------------
def _store(tmp_path):
    return QuotaStore(tmp_path / "q.db")


def _attempt(store, pool, outcome, ts, failure_class=None, client="n8n"):
    store.record_attempt(AttemptEvent(
        ts=ts, client_id=client, provider=pool.split("-")[0], model_id="m/x",
        pool_id=pool, outcome=outcome, failure_class=failure_class))


def test_no_pressure_no_hold(tmp_path):
    g = PoolGuard(_store(tmp_path), mode="enforce")
    assert g.hold_back(pool_id="openrouter-free", pool_role="batch") is False


def test_budget_fraction_pressure(tmp_path):
    st, now = _store(tmp_path), time.time()
    for _ in range(700):
        _attempt(st, "openrouter-free", "served", now - 5)
    g = PoolGuard(st, mode="enforce")
    assert g.pressure("openrouter-free", now)["reason"] == "budget_fraction"
    assert g.hold_back(pool_id="openrouter-free", pool_role="batch", now=now)


def test_congestion_pressure_and_expiry(tmp_path):
    st, now = _store(tmp_path), time.time()
    for _ in range(3):
        _attempt(st, "cloudflare-workers-ai", "failed", now - 30, "congested")
    g = PoolGuard(st, mode="enforce")
    assert g.hold_back(pool_id="cloudflare-workers-ai", pool_role="batch", now=now)
    g2 = PoolGuard(st, mode="enforce", cache_s=0)
    assert not g2.hold_back(pool_id="cloudflare-workers-ai", pool_role="batch",
                            now=now + poolguard.PRESSURE_WINDOW_S + 60)


def test_interactive_is_never_held_back(tmp_path):
    st, now = _store(tmp_path), time.time()
    for _ in range(5):
        _attempt(st, "openrouter-free", "failed", now - 10, "congested")
    g = PoolGuard(st, mode="enforce")
    assert g.hold_back(pool_id="openrouter-free", pool_role="interactive", now=now) is False


def test_shadow_counts_but_never_holds(tmp_path):
    st, now = _store(tmp_path), time.time()
    for _ in range(5):
        _attempt(st, "openrouter-free", "failed", now - 10, "congested")
    g = PoolGuard(st, mode="shadow")
    assert g.hold_back(pool_id="openrouter-free", pool_role="batch", now=now) is False
    assert g.health() == {"mode": "shadow", "would_skip": {"openrouter-free": 1},
                          "skipped": {}}


def test_off_mode_and_bad_mode(tmp_path):
    assert poolguard.parse_mode("ENFORCE") == "enforce"
    assert poolguard.parse_mode("nonsense") == "shadow"
    assert poolguard.parse_mode(None) == "shadow"
    st, now = _store(tmp_path), time.time()
    for _ in range(5):
        _attempt(st, "openrouter-free", "failed", now - 10, "congested")
    assert PoolGuard(st, mode="off").hold_back(
        pool_id="openrouter-free", pool_role="batch", now=now) is False


def test_read_error_fails_open(tmp_path):
    class Boom:
        def attempts_since(self, *_a, **_k):
            raise RuntimeError("db gone")
    g = PoolGuard(Boom(), mode="enforce")
    assert g.hold_back(pool_id="openrouter-free", pool_role="batch") is False


# ----------------------------------------------------------------------
# pool guard (gateway)
# ----------------------------------------------------------------------
def _or_free_skips(resp):
    return [s for s in resp["skipped"] if s["reason"] == "pool_reserved_interactive"]


def _pressure(app):
    now = time.time()
    for _ in range(5):
        app.state.store.record_attempt(AttemptEvent(
            ts=now - 5, client_id="openclaw", provider="openrouter",
            model_id="openrouter/free-router", pool_id="openrouter-free",
            outcome="failed", failure_class="congested"))


@pytest.mark.parametrize("mode,expect_skip", [("shadow", False), ("enforce", True)])
def test_gateway_batch_client_skips_pressured_pool_only_in_enforce(
        tmp_path, mode, expect_skip):
    app, _ = build_recording_app(tmp_path, _ok)
    app.state.pool_guard.mode = mode
    app.state.clients.get("n8n").pool_role = "batch"
    _pressure(app)
    with TestClient(app) as client:
        r = _shadow(client, "n8n", chat_body("classify this email as spam or not"))
    assert bool(_or_free_skips(r)) is expect_skip
    if mode == "shadow":
        assert app.state.pool_guard.would_skip.get("openrouter-free", 0) >= 1


def test_gateway_interactive_client_unaffected_in_enforce(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    app.state.pool_guard.mode = "enforce"
    _pressure(app)
    with TestClient(app) as client:
        r = _shadow(client, "hermes", chat_body("summarise this paragraph"))
    assert not _or_free_skips(r)


def test_pool_role_loads_from_clients_file(tmp_path):
    f = tmp_path / "c.json"
    f.write_text('{"clients":[{"id":"a","key_sha256":"x","pool_role":"batch"},'
                 '{"id":"b","key_sha256":"y"},{"id":"c","key_sha256":"z","pool_role":"weird"}]}')
    c = load_clients(f)
    assert [c.get(i).pool_role for i in "abc"] == ["batch", "interactive", "interactive"]


def test_health_reports_gates(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        h = client.get("/health").json()
    assert h["capability_gates"] == {"vision": True}
    assert h["pool_guard"]["mode"] == "shadow"


# ----------------------------------------------------------------------
# best-free-first ordering (priced free-lane entries, e.g. Groq)
# ----------------------------------------------------------------------
def _set_quality(app, entry_id, chat_q):
    import dataclasses
    reg = app.state.registry
    for i, e in enumerate(reg.entries):
        if e.id == entry_id:
            q = dict(e.quality)
            q["chat"] = chat_q
            reg.entries[i] = dataclasses.replace(e, quality=q)
            return
    raise AssertionError(entry_id)


def _order(app, client):
    r = _shadow(client, "hermes", chat_body("write a short greeting"))
    return [(c["model"], c["lane"], c["estimated_cost_usd"], c["quality"])
            for c in r["candidates"]]


def test_priced_free_lane_entry_never_beats_comparable_zero_cost(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        order = _order(app, client)
    zero = [q for _, l, c, q in order if l != "paid" and c == 0]
    priced = [(m, q) for m, l, c, q in order
              if l not in ("paid", "premium") and c > 0]
    assert zero and priced, order
    best_zero = max(zero)
    names = [m for m, *_ in order]
    for m, q in priced:
        first_zero = min(i for i, (mm, l, c, qq) in enumerate(order)
                         if l not in ("paid", "premium") and c == 0
                         and qq == best_zero)
        if q < best_zero + 2:
            assert names.index(m) > first_zero, (m, order)


def test_clearly_stronger_priced_free_entry_leads(tmp_path):
    app, _ = build_recording_app(tmp_path, _ok)
    with TestClient(app) as client:
        base = _order(app, client)
        zero = [q for _, l, c, q in base if l != "paid" and c == 0]
        assert zero
        _set_quality(app, "groq/gpt-oss-120b", min(5, max(zero) + 2))
        order = _order(app, client)
    if max(zero) + 2 <= 5:
        assert order[0][0] == "groq/gpt-oss-120b", order
