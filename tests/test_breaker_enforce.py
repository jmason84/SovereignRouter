"""v0.15.0 — resting entries are enforced (decision J-2, owner ruling
2026-12-09): "if a model starts erroring, move on to the next one
instead of staying with that one."

Resting entries move behind healthy ones and are never removed. One
request probes a resting scope; a success restores it.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

from conftest import auth, build_app, chat_body  # noqa: E402
from pools import (  # noqa: E402
    PROBE_INTERVAL_S, PROBE_LEASE_S, DemotionTracker, classify_failure,
    classify_truncated_tool_call,
)
from registry import load_registry  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402

REG = load_registry(SRC / "registry.json")
BY_ID = {e.id: e for e in REG.entries}
T0 = 1_799_000_000.0


def _observe(tracker, entry, status, now=T0, body=""):
    tracker.observe(entry=entry, now=now, failure=classify_failure(
        entry=entry, status=status, body_text=body))


# -- tracker -----------------------------------------------------------

def test_model_429_rests_only_that_model_then_admits_one_probe():
    t = DemotionTracker()
    bad, sibling = BY_ID["groq/gpt-oss-120b"], BY_ID["groq/gpt-oss-20b"]
    _observe(t, bad, 429)
    assert t.resting_scope(bad, T0 + 1) == "model"
    assert t.resting_scope(sibling, T0 + 1) is None
    due = T0 + 61
    assert t.resting_scope(bad, due) is None      # due for its probe
    t.claim_probe(bad, due)
    assert t.resting_scope(bad, due + 1) == "model"  # others wait
    # a probe that never reports cannot strand the model
    assert t.resting_scope(bad, due + PROBE_LEASE_S + 1) is None


def test_failed_probe_doubles_the_rest_and_success_restores():
    t = DemotionTracker()
    e = BY_ID["groq/gpt-oss-120b"]
    _observe(t, e, 429)
    t.claim_probe(e, T0 + 61)
    _observe(t, e, 429, now=T0 + 62)
    assert t.resting_scope(e, T0 + 62 + 100) == "model"   # 120 s now
    assert t.resting_scope(e, T0 + 62 + 121) is None
    t.observe(entry=e, failure=None, now=T0 + 200)
    assert t.resting_scope(e, T0 + 200) is None


def test_request_faults_and_truncation_never_rest_a_model():
    t = DemotionTracker()
    e = BY_ID["groq/gpt-oss-120b"]
    for status in (400, 413, 422):
        _observe(t, e, status)
    t.observe(entry=e, failure=classify_truncated_tool_call(e), now=T0)
    assert t.resting_scope(e, T0 + 1) is None


def test_neuron_estimate_alone_does_not_rest_the_pool():
    t = DemotionTracker()
    e = BY_ID["cloudflare/gpt-oss-120b"]
    t.observe(entry=e, failure=None, now=T0, units=10_000_000)
    assert t.resting_scope(e, T0 + 1) is None
    _observe(t, e, 429, body='{"errors":[{"code":4006}]}')
    assert t.resting_scope(e, T0 + 1) == "pool"
    # 429 fix 2026-12-13: a real daily-allocation 4006 rests the pool
    # until UTC midnight + buffer — no probe at the 5-minute interval.
    assert t.resting_scope(e, T0 + PROBE_INTERVAL_S + 1) == "pool"


def test_paid_402_leaves_the_providers_free_routes_alone():
    t = DemotionTracker()
    paid = BY_ID["openrouter/deepseek-v4-flash"]
    free = BY_ID["openrouter/free-router"]
    _observe(t, paid, 402)
    assert t.resting_scope(paid, T0 + 1) == "account"
    assert t.resting_scope(free, T0 + 1) is None
    t.observe(entry=free, failure=None, now=T0 + 2)  # proves no credit
    assert t.resting_scope(paid, T0 + 3) == "account"


def test_401_rests_every_route_of_the_provider():
    t = DemotionTracker()
    _observe(t, BY_ID["groq/gpt-oss-120b"], 401)
    assert t.resting_scope(BY_ID["groq/gpt-oss-20b"], T0 + 1) == "account"


# -- gateway -------------------------------------------------------------

def _ok(model):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                  "total_tokens": 15}})


def _flaky(failing: set, status: int = 503):
    """Fail whichever upstream model is asked first, then keep it
    failing; everything else answers."""
    def handler(model, body, call_no):
        if not failing:
            failing.add(model)
        if model in failing:
            return httpx.Response(status, json={"error": {"message": "no"}})
        return _ok(model)
    return handler


def _post(client, text, **extra):
    return client.post("/v1/chat/completions",
                       json=chat_body(text, model="auto", **extra),
                       headers=auth("hermes"))


def _models(calls):
    return [c["model"] if isinstance(c, dict) else c for c in calls]


def test_next_request_skips_the_model_that_just_failed(tmp_path):
    failing: set = set()
    app, calls = build_recording_app(tmp_path, _flaky(failing))
    with TestClient(app) as client:
        r1 = _post(client, "say hello to the team")
        before = len(calls)
        r2 = _post(client, "write a short greeting")
        health = client.get("/health").json()
    assert r1.status_code == r2.status_code == 200
    assert len(calls) == before + 1        # no wasted call on the bad one
    rec = app.state.telemetry.recent(0)[-1]
    assert any(s["reason"] == "circuit_open:model" for s in rec.skipped)
    assert health["breaker"] == {"enforced": True, "resting_entries": 1}


def test_streaming_requests_skip_it_too(tmp_path):
    failing: set = set()
    app, calls = build_recording_app(tmp_path, _flaky(failing))
    with TestClient(app) as client:
        _post(client, "say hello to the team")
        before = len(calls)
        _post(client, "write a short greeting", stream=True)
    rec = app.state.telemetry.recent(0)[-1]
    assert any(s["reason"] == "circuit_open:model" for s in rec.skipped)
    assert len(calls) >= before + 1


def test_kill_switch_returns_to_observe_only(tmp_path, monkeypatch):
    monkeypatch.setenv("SOVEREIGN_BREAKER_ENFORCE", "0")
    failing: set = set()
    app, calls = build_recording_app(tmp_path, _flaky(failing))
    with TestClient(app) as client:
        _post(client, "say hello to the team")
        before = len(calls)
        _post(client, "write a short greeting")
        health = client.get("/health").json()
    assert len(calls) == before + 2        # tries the bad one again
    assert health["breaker"]["enforced"] is False


def test_resting_models_still_serve_when_nothing_else_exists(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        assert _post(client, "say hello to the team").status_code == 200
        for e in app.state.registry.entries:
            app.state.demotions.observe(
                entry=e, now=time.time(),
                failure=classify_failure(entry=e, status=503))
        r = _post(client, "write a short greeting")
    assert r.status_code == 200
    rec = app.state.telemetry.recent(0)[-1]
    assert any(s["reason"] == "circuit_bypassed_only_candidate"
               for s in rec.skipped)


def test_operator_preference_does_not_promote_a_resting_model(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        body = chat_body("say hello to the team")
        first = client.post("/v1/shadow", json=body, headers=auth("hermes")
                            ).json()["would_route_to"]["model"]
        entry = next(e for e in app.state.registry.entries if e.id == first)
        app.state.demotions.observe(
            entry=entry, now=time.time(),
            failure=classify_failure(entry=entry, status=503))
        r = client.post(
            "/v1/shadow", headers=auth("hermes"),
            json=dict(body, operator_rule_preview={"task": "*",
                                                   "model": first})).json()
    assert r["would_route_to"]["model"] != first
