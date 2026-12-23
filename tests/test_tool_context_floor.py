"""v0.15.3: tool-bearing large-context quality floor, length-finish
stickiness break, finish_reason in the routes ledger.

Evidence (owner order 2026-12-22): a 135k-input tool-planning turn
served by deepinfra/gemma-4-26b-a4b-it (long-context 4, code 3, no
measured tooling) looped to the 8192 cap; stickiness held it for 52
calls. Dec 20-22 ledger: every 8192 cap-out had >60k input tokens.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

from conftest import _chunk, _sse, auth  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402

TOOLS = [{"type": "function",
          "function": {"name": "run_command",
                       "parameters": {"type": "object",
                                      "properties": {
                                          "command": {"type": "string"}}}}}]
LARGE = "analyze this codebase and plan the fix " * 9000   # >32k tokens
SMALL = "restart the nginx container and verify it"


def _entry(id_, model, price, quality):
    return {"id": id_, "provider": "deepinfra", "model": model,
            "base_url": "https://bench.invalid/deepinfra/v1",
            "lane": "paid", "quality": quality,
            "context_tokens": 262144,
            "input_usd_per_million": price,
            "output_usd_per_million": price,
            "latency_p50_ms": 500, "limits": {},
            "verified_until": "2027-06-01", "supports_tools": True,
            "sensitive_cleared": True}


WEAK = _entry("deepinfra/weak-lc", "weak-lc", 0.01,
              {"chat": 3, "code": 3, "infra": 3, "long-context": 4,
               "reasoning": 3})
STRONG = _entry("deepinfra/strong", "strong", 0.10,
                {"chat": 5, "code": 5, "infra": 5, "long-context": 5,
                 "reasoning": 5, "tooling": 5})


def _bench(tmp_path, entries):
    p = tmp_path / "bench.json"
    p.write_text(json.dumps({"version": 1, "models": entries}))
    return p


def _ok(model, finish="stop", content=None):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": finish,
                     "message": {"role": "assistant",
                                 "content": content or f"answer {model}"}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10,
                  "total_tokens": 110}})


def _post(client, text, tools=True, stream=False):
    body = {"model": "auto",
            "messages": [{"role": "user", "content": text}]}
    if tools:
        body["tools"] = TOOLS
    if stream:
        body["stream"] = True
    return client.post("/v1/chat/completions", json=body,
                       headers=auth("hermes"))


def _record(app):
    return app.state.telemetry.recent(0)[-1]


def test_large_tool_turn_skips_weak_long_context_model(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m),
        registry_path=_bench(tmp_path, [WEAK, STRONG]))
    with TestClient(app) as client:
        r = _post(client, LARGE)
    assert r.status_code == 200, r.text
    assert _record(app).model == "deepinfra/strong"
    reasons = {(s["model"], s["reason"]) for s in _record(app).skipped}
    assert ("deepinfra/weak-lc", "tool_context_quality_floor") in reasons


def test_small_tool_turn_weak_model_still_eligible(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m),
        registry_path=_bench(tmp_path, [WEAK, STRONG]))
    with TestClient(app) as client:
        r = _post(client, SMALL)
    assert r.status_code == 200, r.text
    assert _record(app).model == "deepinfra/weak-lc"


def test_large_non_tool_turn_floor_does_not_bind(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m),
        registry_path=_bench(tmp_path, [WEAK, STRONG]))
    with TestClient(app) as client:
        r = _post(client, LARGE, tools=False)
    assert r.status_code == 200, r.text
    assert _record(app).model == "deepinfra/weak-lc"


def test_floor_relaxes_at_last_resort_never_dead_ends(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m),
        registry_path=_bench(tmp_path, [WEAK]))
    with TestClient(app) as client:
        r = _post(client, LARGE)
    assert r.status_code == 200, r.text
    assert _record(app).model == "deepinfra/weak-lc"


def test_length_finish_recorded_and_breaks_stickiness(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m, finish="length",
                                      content="loop " * 100),
        registry_path=_bench(tmp_path, [STRONG]))
    with TestClient(app) as client:
        r = _post(client, SMALL)
    assert r.status_code == 200, r.text
    rec = _record(app)
    assert rec.finish_reason == "length"
    assert any(s.startswith("sticky_broken_length_finish")
               for s in rec.signals)
    assert len(app.state.sticky) == 0


def test_stop_finish_recorded_and_sticky_set(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _ok(m),
        registry_path=_bench(tmp_path, [STRONG]))
    with TestClient(app) as client:
        r = _post(client, SMALL)
    assert r.status_code == 200, r.text
    assert _record(app).finish_reason == "stop"
    assert len(app.state.sticky) == 1


def test_streaming_length_finish_recorded(tmp_path):
    def handler(model, body, n):
        chunks = [_chunk(model, {"role": "assistant",
                                 "content": "partial answer"}),
                  _chunk(model, {}, finish="length")]
        return httpx.Response(
            200, content=_sse(chunks, {"prompt_tokens": 100,
                                       "completion_tokens": 6,
                                       "total_tokens": 106}),
            headers={"content-type": "text/event-stream"})
    app, calls = build_recording_app(
        tmp_path, handler, registry_path=_bench(tmp_path, [STRONG]))
    with TestClient(app) as client:
        r = _post(client, SMALL, stream=True)
    assert r.status_code == 200, r.text
    assert _record(app).finish_reason == "length"
    assert len(app.state.sticky) == 0
