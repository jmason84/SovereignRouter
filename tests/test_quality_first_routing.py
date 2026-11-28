"""Quality-first routing (v0.11.0, owner directive 2026-11-28).

Jordan's words: "we want to go for the best free model for the task
before us, next the best cheap model for the task before us, and then
the best premium model — where necessary… we don't want to make it
unusable trying to just use free models."

Four mechanisms (design note quality-first-routing-design-2026-11-28,
measurements on the Nov 25–27 ledger):

  * TOOL_FREE_FLOOR = 4: on tool-bearing turns a free entry below
    selection quality 4 is held out of the free pass into a tail
    behind the paid lane (never removed — reachable at exhaustion
    and by pin). Telemetry-flagged free entries join the same tail
    (tool_error_rate_excluded); flagged paid entries keep the v0.10.2
    within-tier demotion.
  * Tool-turn sort is lane-bucketed: quality leads inside the free
    bucket, cheapest-best inside paid, premium last. Non-tool turns
    keep the legacy ordering byte-identical.
  * Sticky can no longer resurrect a held-out entry (the hole that
    defeated v0.10.2: 79% of the flagged free-router's agent serves
    arrived via sticky re-insertion at position 0).
  * FREE_ATTEMPT_LIMIT = 3 + the in-request scope breaker: after 3
    failed free attempts the walk steps up to paid (stepped-over free
    stays as fallback behind paid; the sensitive wall is NOT relaxed
    for the step-up), and a pool/account-shaped failure burns its
    scope for the rest of the request (53.9% of failed attempts in
    the census were scope-mate repeats), with an only-option bypass
    so the burn never kills a turn.

This narrows the 2026-11-12 rule "expend ALL free tiers before paid"
to "expend all QUALIFIED free tiers before paid" for tool turns, and
bounds the free walk for all turns.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

from conftest import _chunk, _sse, auth, build_app  # noqa: E402
from quota import QuotaStore  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402
from toolstats import ToolErrorTracker  # noqa: E402

TOOLS = [{"type": "function",
          "function": {"name": "run_command",
                       "parameters": {"type": "object",
                                      "properties": {
                                          "command": {"type": "string"}}}}}]
TEXT = "restart the nginx container and verify it"
STEPUP = "free_attempt_limit_paid_stepup"


def _shadow(client, with_tools=True, who="hermes"):
    body = {"model": "auto",
            "messages": [{"role": "user", "content": TEXT}]}
    if with_tools:
        body["tools"] = TOOLS
    r = client.post("/v1/shadow", json=body, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


def _seed_flagged(app, model_id, samples=120, errors=41):
    now = time.time()
    for i in range(samples):
        app.state.toolstats.record(model_id, i < errors, now=now - i)


def _last_record(app):
    return app.state.telemetry.recent(0)[-1]


# ----------------------------------------------------------------------
# synthetic benches for the walk-level tests
# ----------------------------------------------------------------------

def _entry(id_, provider, model, lane, latency, price=0.0, quality=5,
           cleared=False):
    q = {"chat": quality, "code": quality, "infra": quality,
         "long-context": quality, "reasoning": quality,
         "tooling": quality}
    return {"id": id_, "provider": provider, "model": model,
            "base_url": f"https://bench.invalid/{provider}/v1",
            "lane": lane, "quality": q, "context_tokens": 200000,
            "input_usd_per_million": price,
            "output_usd_per_million": price,
            "latency_p50_ms": latency, "limits": {},
            "verified_until": "2027-01-01",
            "sensitive_cleared": cleared}


def _bench(tmp_path, entries):
    p = tmp_path / "bench-registry.json"
    p.write_text(json.dumps({"version": 1, "models": entries}))
    return p


def _ok(model):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant",
                                 "content": f"answer from {model}"}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10,
                  "total_tokens": 110}})


def _handler(failures):
    """failures: upstream model -> (status, body text). Anything not
    listed serves; streaming requests get SSE."""
    def handle(model, body, call_no):
        if model in failures:
            status, text = failures[model]
            return httpx.Response(status, text=text)
        if body.get("stream"):
            chunks = [_chunk(model, {"role": "assistant", "content": "Hello "}),
                      _chunk(model, {"content": "world"}),
                      _chunk(model, {}, finish="stop")]
            return httpx.Response(
                200, content=_sse(chunks, {"prompt_tokens": 100,
                                            "completion_tokens": 6,
                                            "total_tokens": 106}),
                headers={"content-type": "text/event-stream"})
        return _ok(model)
    return handle


def _called(calls):
    return [c["model"] for c in calls]


BENCH_A = [  # four qualified free + two paid, distinct latencies
    _entry("groq/free-a", "groq", "free-a", "private-free", 100),
    _entry("openrouter/free-b", "openrouter", "free-b", "private-free", 200),
    _entry("deepseek/free-c", "deepseek", "free-c", "private-free", 300),
    _entry("ollama/free-d", "ollama", "free-d", "private-free", 400),
    _entry("deepinfra/paid-a", "deepinfra", "paid-a", "paid", 150, price=0.1),
    _entry("zai/paid-b", "zai", "paid-b", "paid", 250, price=0.2),
]


# ----------------------------------------------------------------------
# selection: the floor, the tail, the sort
# ----------------------------------------------------------------------

def test_tool_turn_holds_subfloor_free_entries_to_tail(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        d = _shadow(client)
        ids = [c["model"] for c in d["candidates"]]
        lanes = {c["model"]: c["lane"] for c in d["candidates"]}
        # the qualified free leader heads the list
        assert ids[0] == "groq/gpt-oss-120b"
        # every sub-floor free entry (selection quality 3 for infra)
        # sits behind ALL paid candidates, annotated with the reason
        paid_idx = [i for i, m in enumerate(ids)
                    if lanes[m] in ("paid", "premium")]
        for held in ("openrouter/free-router", "groq/qwen3.6-27b",
                     "groq/qwen3.8-27b"):
            assert held in ids
            assert ids.index(held) > max(paid_idx)
            assert {"model": held,
                    "reason": "free_quality_floor"} in d["skipped"]


def test_non_tool_turn_is_not_floored(tmp_path):
    # Guard (passed pre-change too): the floor is a tool-turn rule.
    app = build_app(tmp_path)
    with TestClient(app) as client:
        d = _shadow(client, with_tools=False)
        assert not any(s["reason"] in ("free_quality_floor",
                                       "tool_error_rate_excluded")
                       for s in d["skipped"])
        # legacy cost-led order: the $0 free-router still leads
        assert d["candidates"][0]["model"] == "openrouter/free-router"


def test_tool_turn_sort_quality_leads_free_cost_leads_paid(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        d = _shadow(client)
        cands = d["candidates"]
        free_main = [c for c in cands
                     if c["lane"] in ("private-free", "public-only-free")
                     and c["quality"] >= 4]
        assert [c["quality"] for c in free_main] == \
            sorted((c["quality"] for c in free_main), reverse=True)
        paid = [c for c in cands if c["lane"] == "paid"]
        costs = [c["estimated_cost_usd"] for c in paid]
        assert costs == sorted(costs)


def test_flagged_paid_entry_keeps_within_tier_demotion(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        base = _shadow(client)
        paid_first = next(c["model"] for c in base["candidates"]
                          if c["lane"] == "paid")
        _seed_flagged(app, paid_first)
        d = _shadow(client)
        ids = [c["model"] for c in d["candidates"]]
        lanes = {c["model"]: c["lane"] for c in d["candidates"]}
        # still in the paid segment (not the free tail), demoted
        # behind the other paid entries, with the v0.10.2 annotation
        paid_ids = [m for m in ids if lanes[m] == "paid"]
        assert paid_ids[-1] == paid_first
        assert {"model": paid_first,
                "reason": "tool_error_rate_demoted"} in d["skipped"]
        assert {"model": paid_first,
                "reason": "tool_error_rate_excluded"} not in d["skipped"]


def test_pin_still_reaches_a_floored_entry(tmp_path):
    # Guard (passed pre-change too): J-1 — the floor is a
    # pin-overridable quality gate; only enabled + the sensitive
    # wall bind a pin absolutely.
    app = build_app(tmp_path)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "openrouter/free-router",
                              "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        assert r.headers["X-Sovereign-Model"] == "openrouter/free-router"


# ----------------------------------------------------------------------
# sticky: no resurrection of held-out entries
# ----------------------------------------------------------------------

def test_sticky_cannot_resurrect_a_flagged_entry(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        msgs = [{"role": "system", "content": "You are an infra agent."},
                {"role": "user", "content": TEXT}]
        r1 = client.post("/v1/chat/completions",
                         json={"model": "auto", "messages": msgs,
                               "tools": TOOLS},
                         headers=auth("hermes"))
        assert r1.status_code == 200, r1.text
        first = r1.headers["X-Sovereign-Model"]
        assert first == "groq/gpt-oss-120b"
        _seed_flagged(app, first)
        msgs2 = msgs + [{"role": "assistant", "content": "done"},
                        {"role": "user", "content": "now check it again"}]
        r2 = client.post("/v1/chat/completions",
                         json={"model": "auto", "messages": msgs2,
                               "tools": TOOLS},
                         headers=auth("hermes"))
        assert r2.status_code == 200, r2.text
        # the flagged sticky model is NOT re-inserted at position 0;
        # the turn serves the next qualified candidate instead
        assert r2.headers["X-Sovereign-Model"] != first
        rec = _last_record(app)
        assert {"model": first,
                "reason": "sticky_held_out_quality_first"} in rec.skipped


def test_sticky_cannot_resurrect_a_subfloor_entry(tmp_path):
    app = build_app(tmp_path)
    with TestClient(app) as client:
        # turn 1 is a CHAT turn: no floor, the $0 free-router leads
        # and becomes the conversation's sticky model
        msgs = [{"role": "system", "content": "You are an infra agent."},
                {"role": "user", "content": TEXT}]
        r1 = client.post("/v1/chat/completions",
                         json={"model": "auto", "messages": msgs},
                         headers=auth("hermes"))
        assert r1.headers["X-Sovereign-Model"] == "openrouter/free-router"
        # turn 2 in the same conversation bears tools: free-router is
        # sub-floor for tool turns and must not be resurrected
        msgs2 = msgs + [{"role": "assistant", "content": "done"},
                        {"role": "user", "content": "now check it again"}]
        r2 = client.post("/v1/chat/completions",
                         json={"model": "auto", "messages": msgs2,
                               "tools": TOOLS},
                         headers=auth("hermes"))
        assert r2.status_code == 200, r2.text
        assert r2.headers["X-Sovereign-Model"] == "groq/gpt-oss-120b"
        rec = _last_record(app)
        assert {"model": "openrouter/free-router",
                "reason": "sticky_held_out_quality_first"} in rec.skipped


# ----------------------------------------------------------------------
# the walk: free-attempt limit + step-up
# ----------------------------------------------------------------------

def test_free_attempt_limit_steps_up_to_paid(tmp_path):
    reg = _bench(tmp_path, BENCH_A)
    app, calls = build_recording_app(
        tmp_path, _handler({"free-a": (500, "boom"),
                            "free-b": (500, "boom"),
                            "free-c": (500, "boom")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        # three free failures, then the step-up — free-d is NOT walked
        assert _called(calls) == ["free-a", "free-b", "free-c", "paid-a"]
        assert r.headers["X-Sovereign-Model"] == "deepinfra/paid-a"
        rec = _last_record(app)
        assert rec.escalated is True
        assert STEPUP in rec.escalation_reasons
        assert f"paid_stepup:deepinfra/paid-a" in rec.signals


def test_below_the_limit_the_free_walk_continues(tmp_path):
    reg = _bench(tmp_path, BENCH_A)
    app, calls = build_recording_app(
        tmp_path, _handler({"free-a": (500, "boom"),
                            "free-b": (500, "boom")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        assert _called(calls) == ["free-a", "free-b", "free-c"]
        assert r.headers["X-Sovereign-Model"] == "deepseek/free-c"
        rec = _last_record(app)
        assert rec.escalated is False
        assert STEPUP not in rec.escalation_reasons


def test_step_up_applies_to_non_tool_turns_too(tmp_path):
    reg = _bench(tmp_path, BENCH_A)
    app, calls = build_recording_app(
        tmp_path, _handler({"free-a": (500, "boom"),
                            "free-b": (500, "boom"),
                            "free-c": (500, "boom")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto",
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        assert _called(calls) == ["free-a", "free-b", "free-c", "paid-a"]
        rec = _last_record(app)
        assert STEPUP in rec.escalation_reasons


SENSITIVE_TEXT = (
    "restart the nginx container, then check the deploy endpoint "
    "https://deploy:s3cr3tpass@192.168.0.166:8443/status and report back")


def test_step_up_for_sensitive_turn_serves_only_cleared_paid(tmp_path):
    bench = [dict(e) for e in BENCH_A]
    for e in bench:
        if e["id"] == "zai/paid-b":
            e["sensitive_cleared"] = True
    reg = _bench(tmp_path, bench)
    app, calls = build_recording_app(
        tmp_path, _handler({"free-a": (500, "boom"),
                            "free-b": (500, "boom"),
                            "free-c": (500, "boom")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user",
                                            "content": SENSITIVE_TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        # uncleared paid-a is never attempted; cleared paid-b serves
        assert _called(calls) == ["free-a", "free-b", "free-c", "paid-b"]
        assert r.headers["X-Sovereign-Model"] == "zai/paid-b"


def test_step_up_never_relaxes_the_sensitive_wall(tmp_path):
    # No paid entry is cleared: the step-up must return empty and the
    # stepped-over free fallback serves — paid is never attempted.
    reg = _bench(tmp_path, BENCH_A)
    app, calls = build_recording_app(
        tmp_path, _handler({"free-a": (500, "boom"),
                            "free-b": (500, "boom"),
                            "free-c": (500, "boom")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user",
                                            "content": SENSITIVE_TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        assert _called(calls) == ["free-a", "free-b", "free-c", "free-d"]
        assert r.headers["X-Sovereign-Model"] == "ollama/free-d"
        rec = _last_record(app)
        assert STEPUP not in rec.escalation_reasons


# ----------------------------------------------------------------------
# the walk: scope breaker
# ----------------------------------------------------------------------

BENCH_B = [  # two entries on one account (deepinfra) + a groq free
    _entry("deepinfra/free-a", "deepinfra", "df-a", "private-free", 100),
    _entry("deepinfra/free-b", "deepinfra", "df-b", "private-free", 200),
    _entry("groq/free-c", "groq", "gr-c", "private-free", 300),
    _entry("zai/paid-a", "zai", "zai-a", "paid", 150, price=0.1),
]


def test_account_failure_burns_the_account_for_the_request(tmp_path):
    reg = _bench(tmp_path, BENCH_B)
    app, calls = build_recording_app(
        tmp_path, _handler({"df-a": (402, "payment required")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        # df-b is never attempted: its account already failed
        assert _called(calls) == ["df-a", "gr-c"]
        rec = _last_record(app)
        assert {"model": "deepinfra/free-b",
                "reason": "scope_burned:deepinfra"} in rec.skipped


def test_pool_failure_burns_the_pool_for_the_request(tmp_path):
    bench = [
        _entry("openrouter/free-a", "openrouter", "model-a:free",
               "private-free", 100),
        _entry("openrouter/free-b", "openrouter", "model-b:free",
               "private-free", 200),
        _entry("groq/free-c", "groq", "gr-c", "private-free", 300),
        _entry("zai/paid-a", "zai", "zai-a", "paid", 150, price=0.1),
    ]
    reg = _bench(tmp_path, bench)
    app, calls = build_recording_app(
        tmp_path,
        _handler({"model-a:free": (429, "daily limit for free-models reached")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        assert _called(calls) == ["model-a:free", "gr-c"]
        rec = _last_record(app)
        assert {"model": "openrouter/free-b",
                "reason": "scope_burned:openrouter-free"} in rec.skipped


def test_burn_bypass_when_everything_left_is_burned(tmp_path):
    bench = [
        _entry("deepinfra/free-a", "deepinfra", "df-a", "private-free", 100),
        _entry("deepinfra/free-b", "deepinfra", "df-b", "private-free", 200),
    ]
    reg = _bench(tmp_path, bench)
    app, calls = build_recording_app(
        tmp_path, _handler({"df-a": (402, "payment required")}),
        registry_path=reg)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json={"model": "auto", "tools": TOOLS,
                              "messages": [{"role": "user", "content": TEXT}]},
                        headers=auth("hermes"))
        assert r.status_code == 200, r.text
        # the burn never kills the turn: df-b is attempted as the
        # last resort and serves
        assert _called(calls) == ["df-a", "df-b"]
        assert r.headers["X-Sovereign-Model"] == "deepinfra/free-b"
        rec = _last_record(app)
        assert {"model": "deepinfra/free-b",
                "reason": "scope_burn_bypassed_only_candidate"} in rec.skipped


def test_scope_burn_applies_on_the_streaming_path(tmp_path):
    reg = _bench(tmp_path, BENCH_B)
    app, calls = build_recording_app(
        tmp_path, _handler({"df-a": (402, "payment required")}),
        registry_path=reg)
    with TestClient(app) as client:
        with client.stream("POST", "/v1/chat/completions",
                           json={"model": "auto", "tools": TOOLS,
                                 "stream": True,
                                 "messages": [{"role": "user",
                                               "content": TEXT}]},
                           headers=auth("hermes")) as r:
            assert r.status_code == 200
            text = "".join(r.iter_text())
        assert "Hello" in text
        assert _called(calls) == ["df-a", "gr-c"]
        rec = _last_record(app)
        assert {"model": "deepinfra/free-b",
                "reason": "scope_burned:deepinfra"} in rec.skipped
