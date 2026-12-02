"""v0.13.0 — upstream slow-response (dribble) cutoff (issue #35
follow-up).

The incident (diagnosed 2026-12-01, after v0.12.0 shipped): the
TTFT cutoff killed silent hangs, but the free bench's dominant
stall shape changed — an upstream now sends its first token
promptly, then generates at a crawl: lines every <60 s, so neither
the TTFT cutoff (40 s, first token) nor the v0.8.2 inter-chunk
stall bound (60 s of silence) ever fires, and the attempt lands as
a clean 200 after minutes (ledger: groq/gpt-oss-120b upstream_ms
305,503; unorouter/gemini-3.5-flash-lite 415,531 ms for 116 output
tokens; Hermes p90 upstream latency 303 s over the window; a live
`hermes -z` probe timed out at 120 s with no answer).

This file pins the fix:
  (a) a configurable generation-rate cutoff
      (``slow_response_budget_s`` / ``slow_response_min_rate_tps``,
      env SOVEREIGN_SLOW_RESPONSE_BUDGET_S /
      SOVEREIGN_SLOW_RESPONSE_MIN_RATE_TPS, defaults 120 s / 8
      tok/s) aborts a streaming attempt whose sustained generation
      rate sits below the floor once the attempt is older than the
      budget — pre-commit it fails over in the existing selection
      order (the tool path, buffered to completion, always can);
      post-commit it takes the ADD-06 typed termination, like every
      stream bound;
  (b) the abort lands in the attempt ledger as its own failure
      class ``upstream_slow`` (model scope), carrying the budget,
      the rate floor and the elapsed ms, and feeds the demotion
      tracker the way a model-scope congested failure does
      (would_demote annotation), plus the v0.8.2 stream-abort
      entry cooldown;
  (c) the discriminator is RATE, not elapsed: a long generation at
      a healthy rate is never cut, and the same dribble serves when
      the floor is configured below its rate — the values are
      knobs, not constants;
  (d) the happy path is unaffected, and the non-streaming path
      (already bounded end-to-end by the TTFT cutoff) records no
      slow rows.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from conftest import (RAW_KEYS, _all_text, _chunk, _sse, auth,  # noqa: E402
                      chat_body, fake_upstream)
from gateway import GatewayConfig, create_app  # noqa: E402
from pools import (FAILURE_CLASSES, DemotionTracker,  # noqa: E402
                   classify_slow)
from registry import load_registry  # noqa: E402

PIN = "groq/gpt-oss-120b"
PIN_MODEL = "openai/gpt-oss-120b"
SRC = Path(__file__).resolve().parent.parent / "src"
# Test knobs: judge after 0.3 s of attempt age, at a 50 tok/s floor
# (the fixture dribble runs at ~5 tok/s; the fixture fast stream at
# thousands). Production defaults are 120 s / 8 tok/s.
BUDGET = 0.3
FLOOR = 50.0

TOOLS = [{"type": "function",
          "function": {"name": "run_command",
                       "description": "run a shell command",
                       "parameters": {"type": "object",
                                      "properties": {
                                          "command": {"type": "string"}},
                                      "required": ["command"]}}}]


def _sha(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def _app(tmp_path, handler, **cfg_kwargs):
    tmp_path.mkdir(parents=True, exist_ok=True)
    clients_file = tmp_path / "clients.json"
    clients_file.write_text(json.dumps({
        "admin_key_sha256": _sha(RAW_KEYS["admin"]),
        "clients": [
            {"id": "hermes", "key_sha256": _sha(RAW_KEYS["hermes"]),
             "lanes": ["private-free", "paid", "public-only-free"],
             "premium_allowed": False, "daily_target_usd": 1.0},
        ],
    }))
    cfg = GatewayConfig(
        state_dir=tmp_path / "state",
        clients_path=clients_file,
        registry_path=SRC / "registry.json",
        provider_keys={"groq": "fake", "openrouter": "fake",
                       "deepinfra": "fake", "ollama": "fake",
                       "openai": "fake", "deepseek": "fake", "zai": "fake",
                       "cloudflare": "fake", "google": "fake"},
        **cfg_kwargs)
    return create_app(cfg, upstream_transport=httpx.MockTransport(handler))


def _last_record(app):
    return app.state.telemetry.recent(0)[-1]


def _attempts(app, model_id):
    return [a for a in app.state.store.attempts_since(0)
            if a["model_id"] == model_id]


def _sse_bytes(chunks) -> bytes:
    return b"".join(f"data: {json.dumps(c)}\n\n".encode() for c in chunks)


class _DribbleStream(httpx.AsyncByteStream):
    """Sends the head bytes at once, then one tiny SSE line every
    ``interval`` s, ``count`` times, then the tail. Lines arrive far
    inside any stall bound, but the generation rate is a crawl —
    the production dribble shape, compressed."""

    def __init__(self, head: bytes, line: bytes, tail: bytes,
                 count: int, interval: float, request: httpx.Request):
        self._head, self._line, self._tail = head, line, tail
        self._count, self._interval = count, interval
        self._request = request

    async def __aiter__(self):
        yield self._head
        for _ in range(self._count):
            await asyncio.sleep(self._interval)
            yield self._line
        yield self._tail


class _FastStream(httpx.AsyncByteStream):
    """Many large chunks in quick succession: a LONG stream (well
    past any test budget) at a healthy rate."""

    def __init__(self, line: bytes, count: int, interval: float,
                 tail: bytes, request: httpx.Request):
        self._line, self._count = line, count
        self._interval, self._tail = interval, tail
        self._request = request

    async def __aiter__(self):
        for _ in range(self._count):
            yield self._line
            await asyncio.sleep(self._interval)
        yield self._tail


def _text_dribble(model, request):
    head = _sse_bytes([
        _chunk(model, {"role": "assistant", "content": "A"})])
    line = f"data: {json.dumps(_chunk(model, {'content': 'a'}))}\n\n".encode()
    tail = _sse_bytes([_chunk(model, {}, finish="stop")]) + b"data: [DONE]\n\n"
    # 40 lines x 0.05 s = 2.0 s of crawl at ~5 tok/s if never cut.
    return httpx.Response(
        200, stream=_DribbleStream(head, line, tail, 40, 0.05, request),
        headers={"content-type": "text/event-stream"})


def _tool_dribble(model, request):
    head = _sse_bytes([
        _chunk(model, {"role": "assistant", "tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "run_command", "arguments": ""}}]})])
    frag = {"tool_calls": [
        {"index": 0, "function": {"arguments": "x"}}]}
    line = f"data: {json.dumps(_chunk(model, frag))}\n\n".encode()
    tail = _sse_bytes([_chunk(model, {}, finish="tool_calls")]) \
        + b"data: [DONE]\n\n"
    return httpx.Response(
        200, stream=_DribbleStream(head, line, tail, 40, 0.05, request),
        headers={"content-type": "text/event-stream"})


async def _handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    model = body["model"]
    text = _all_text(body)
    if model == PIN_MODEL and "DRIBBLETEXT" in text and body.get("stream"):
        return _text_dribble(model, request)
    if model == PIN_MODEL and "DRIBBLETOOL" in text and body.get("stream"):
        return _tool_dribble(model, request)
    if model == PIN_MODEL and "FASTSTREAM" in text and body.get("stream"):
        line = _sse_bytes([_chunk(model, {"content": "x" * 400})])
        tail = _sse_bytes([_chunk(model, {}, finish="stop")]) \
            + b"data: [DONE]\n\n"
        # 30 chunks x 400 chars over ~0.6 s: long past the budget,
        # thousands of tok/s — must never be cut.
        return httpx.Response(
            200, stream=_FastStream(line, 30, 0.02, tail, request),
            headers={"content-type": "text/event-stream"})
    return fake_upstream(request)


def _slow_cfg(**over):
    cfg = dict(slow_response_budget_s=BUDGET,
               slow_response_min_rate_tps=FLOOR,
               stream_stall_timeout_s=5.0)
    cfg.update(over)
    return cfg


# ----------------------------------------------------------------------
# taxonomy: the class exists, is model-scoped, and feeds the demotion
# tracker the way a model-scope congested failure does
# ----------------------------------------------------------------------
def test_slow_taxonomy_and_demotion_feed():
    assert "upstream_slow" in FAILURE_CLASSES
    reg = load_registry(SRC / "registry.json")
    entry = next(e for e in reg.entries if e.id == PIN)
    failure = classify_slow(entry)
    assert failure.failure_class == "upstream_slow"
    assert failure.scope == "model"
    assert failure.target == PIN

    tracker = DemotionTracker()
    annotations = tracker.observe(entry=entry, failure=failure,
                                  now=1_000.0)
    assert annotations and annotations[0]["action"] == "would_demote"
    assert annotations[0]["failure_class"] == "upstream_slow"
    assert annotations[0]["scope"] == "model"
    assert annotations[0]["target"] == PIN
    assert tracker.state_for("model", PIN, 1_000.0) == "demoted"
    # Model base cooldown (60 s, the congested model-scope shape):
    # the demotion is bounded and self-healing, never permanent.
    assert annotations[0]["until"] == pytest.approx(1_060.0)


# ----------------------------------------------------------------------
# (a)+(b) text path: the dribble commits at first content, so the
# abort takes the ADD-06 shape (typed termination, 502 record) —
# but the attempt ledgers as upstream_slow, NOT transient, and the
# entry is demoted + cooled
# ----------------------------------------------------------------------
def test_text_dribble_cut_and_classified_slow(tmp_path):
    app = _app(tmp_path, _handler, **_slow_cfg())
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("DRIBBLETEXT please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"dribble cut took {elapsed:.1f}s (crawl was 2s+)"
    assert "A" in r.text                      # first content committed
    assert "stream_interrupted" in r.text     # ADD-06 termination
    rec = _last_record(app)
    assert rec.status == 502
    assert rec.model == PIN
    assert f"upstream_slow:{PIN}" in rec.signals
    assert f"upstream_hang:{PIN}" not in rec.signals

    rows = _attempts(app, PIN)
    assert rows and rows[-1]["outcome"] == "failed"
    assert rows[-1]["failure_class"] == "upstream_slow"
    assert rows[-1]["scope"] == "model"
    assert rows[-1]["scope_target"] == PIN
    # The ledger row carries the budget, the floor and the elapsed.
    body = rows[-1]["error_body"] or ""
    assert "slow_response" in body and "elapsed" in body
    demote = json.loads(rows[-1]["would_demote"] or "[]")
    assert any(a["failure_class"] == "upstream_slow"
               and a["action"] == "would_demote" for a in demote)
    assert app.state.demotions.state_for("model", PIN,
                                         time.time()) == "demoted"
    # A streaming slow abort is a streaming abort: the v0.8.2 entry
    # cooldown applies, so a client retry does not re-pick it.
    until = app.state.store.stream_cooldown_until(PIN)
    assert until is not None and until > time.time() + 60
    # The daily failure rollup counts the new class too.
    roll = app.state.store.failure_rollup(0, time.time() + 60)
    assert roll["upstream_slow_total"] == 1
    assert roll["upstream_slow_models"] == [(PIN, 1)]


# ----------------------------------------------------------------------
# (a) tool path: chunks are buffered to completion, so the dribble
# abort is PRE-commit and fails over — the client gets the sibling's
# complete tool call, never a partial stream
# ----------------------------------------------------------------------
def test_tool_dribble_cut_pre_commit_and_fails_over(tmp_path):
    app = _app(tmp_path, _handler, **_slow_cfg())
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("DRIBBLETOOL USE_TOOL please",
                                       model=PIN, stream=True,
                                       tools=TOOLS),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"tool dribble cut took {elapsed:.1f}s"
    assert r.status_code == 200
    assert "stream_interrupted" not in r.text
    # The client receives the SIBLING's complete tool call: the
    # argument fragments reassemble to the sibling's arguments, and
    # none of the pinned model's dribbled fragments leak through.
    args = ""
    for line in r.text.splitlines():
        if not line.startswith("data: {"):
            continue
        for choice in json.loads(line[5:]).get("choices") or []:
            for tc in (choice.get("delta") or {}).get("tool_calls") or []:
                args += (tc.get("function") or {}).get("arguments") or ""
    assert args == '{"command": "ls"}'
    rec = _last_record(app)
    assert rec.status == 200
    assert rec.model != PIN
    assert {"model": PIN, "reason": "upstream_slow"} in rec.skipped
    assert f"upstream_slow:{PIN}" in rec.signals
    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "upstream_slow"
    assert rows[-1]["scope"] == "model"


# ----------------------------------------------------------------------
# (c) rate, not elapsed: a stream that runs LONGER than the budget
# at a healthy rate serves from the pinned model, uncut
# ----------------------------------------------------------------------
def test_long_fast_stream_is_never_cut(tmp_path):
    app = _app(tmp_path, _handler, **_slow_cfg())
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("FASTSTREAM please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed > BUDGET        # the stream really outlived the budget
    assert r.status_code == 200
    assert "stream_interrupted" not in r.text
    assert _last_record(app).model == PIN
    rows = _attempts(app, PIN)
    assert rows and all(row["failure_class"] is None for row in rows)


# ----------------------------------------------------------------------
# (c) configurability: the SAME dribble serves when the floor is
# configured below its rate — the values are knobs, not constants;
# and the production defaults are the shipped ones
# ----------------------------------------------------------------------
def test_floor_is_configurable(tmp_path):
    app = _app(tmp_path, _handler,
               **_slow_cfg(slow_response_min_rate_tps=0.5))
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body("DRIBBLETEXT please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
    assert r.status_code == 200
    assert "stream_interrupted" not in r.text
    assert _last_record(app).model == PIN     # dribble served, uncut
    rows = _attempts(app, PIN)
    assert rows and all(row["failure_class"] is None for row in rows)


def test_default_slow_knobs():
    import gateway
    assert gateway.SLOW_RESPONSE_BUDGET_S == 120.0
    assert gateway.SLOW_RESPONSE_MIN_RATE_TPS == 8.0
    cfg = GatewayConfig()
    assert cfg.slow_response_budget_s == gateway.SLOW_RESPONSE_BUDGET_S
    assert cfg.slow_response_min_rate_tps == \
        gateway.SLOW_RESPONSE_MIN_RATE_TPS


# ----------------------------------------------------------------------
# (d) happy path: normal fast requests (stream + non-stream) record
# no slow rows anywhere, even with tight test knobs
# ----------------------------------------------------------------------
def test_happy_path_records_no_slow(tmp_path):
    app = _app(tmp_path, _handler, **_slow_cfg())
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body("plain conversation", model=PIN),
                        headers=auth("hermes"))
        r2 = client.post("/v1/chat/completions",
                         json=chat_body("plain stream", model=PIN,
                                        stream=True),
                         headers=auth("hermes"))
    assert r.status_code == 200 and r2.status_code == 200
    rows = _attempts(app, PIN)
    assert rows and all(row["failure_class"] is None for row in rows)
    roll = app.state.store.failure_rollup(0, time.time() + 60)
    assert roll["upstream_slow_total"] == 0
