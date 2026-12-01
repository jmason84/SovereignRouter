"""v0.12.0 — upstream hang cutoff (issue #35).

The incident (diagnosed 2026-12-01): free upstreams intermittently
HANG — the request is accepted and no output is produced for
150-300+ s (ledger: single Hermes calls at upstream_ms 303,779 /
302,611 / 302,476-for-4-tokens; Hermes aborted others client-side
after ~284 s of silence). The cascade failed over on ERRORS (429
etc.) but a hang is silence, not an error, so nothing cut over; the
only backstop was Hermes' own stale-provider watchdog (~240-300 s).

This file pins the fix:
  (a) a configurable time-to-first-token cutoff
      (``ttft_cutoff_s``, env SOVEREIGN_TTFT_CUTOFF_S, default 40 s)
      aborts a silent attempt on BOTH the non-streaming and the
      streaming path and fails over to the next candidate in the
      existing selection order;
  (b) the abort lands in the attempt ledger as its own failure class
      ``upstream_hang`` (model scope), carrying the cutoff and the
      elapsed ms, and feeds the demotion tracker the way a
      model-scope congested failure does (would_demote annotation);
  (c) reconciliation with the v0.8.2 stream bounds: the TTFT cutoff
      governs the pre-first-line bound (effective bound = min of the
      two knobs, so the older first-chunk knob can only tighten it),
      the inter-chunk stall bound is untouched — and a mid-stream
      stall still classifies as a transport failure, NOT a hang;
  (d) the happy path is unaffected: a slow-but-alive upstream inside
      the cutoff serves normally, and no hang rows appear.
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
                   classify_hang)
from registry import load_registry  # noqa: E402

PIN = "groq/gpt-oss-120b"
PIN_MODEL = "openai/gpt-oss-120b"
SRC = Path(__file__).resolve().parent.parent / "src"
HANG_S = 30.0  # the simulated wedge: far beyond every test cutoff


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


class _SilentStream(httpx.AsyncByteStream):
    """Accepts the connection and sends NOTHING — the issue #35 hang,
    in stream form."""

    def __init__(self, request: httpx.Request):
        self._request = request

    async def __aiter__(self):
        await asyncio.sleep(HANG_S)
        yield b""  # never reached inside a test cutoff


class _DripStream(httpx.AsyncByteStream):
    """Yields part 1, sleeps, yields part 2 (mirrors the v0.8.2
    fixture: a slow start or a mid-stream wedge, depending on part 1)."""

    def __init__(self, part1: bytes, part2: bytes, drip_s: float,
                 request: httpx.Request):
        self._parts = (part1, part2)
        self._drip = drip_s
        self._request = request

    async def __aiter__(self):
        yield self._parts[0]
        await asyncio.sleep(self._drip)
        yield self._parts[1]


def _sse_bytes(chunks) -> bytes:
    return b"".join(f"data: {json.dumps(c)}\n\n".encode() for c in chunks)


def _text_chunks(model, *texts):
    return [_chunk(model, {"role": "assistant", "content": texts[0]})] + \
           [_chunk(model, {"content": t}) for t in texts[1:]]


async def _handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    model = body["model"]
    text = _all_text(body)
    if model == PIN_MODEL and "HANGJSON" in text and not body.get("stream"):
        await asyncio.sleep(HANG_S)  # accepted, then silence
        return fake_upstream(request)
    if model == PIN_MODEL and "HANGSTREAM" in text and body.get("stream"):
        return httpx.Response(
            200, stream=_SilentStream(request),
            headers={"content-type": "text/event-stream"})
    if model == PIN_MODEL and "SLOWSTART" in text and body.get("stream"):
        payload = _sse_bytes(_text_chunks(model, "Hello ", "world")
                             + [_chunk(model, {}, finish="stop")])
        return httpx.Response(
            200, stream=_DripStream(b"", payload, 3.0, request),
            headers={"content-type": "text/event-stream"})
    if model == PIN_MODEL and "STALL" in text and body.get("stream"):
        payload = _sse_bytes(_text_chunks(model, "AAA "))
        rest = _sse_bytes(_text_chunks(model, "BBB")
                          + [_chunk(model, {}, finish="stop")])
        return httpx.Response(
            200, stream=_DripStream(payload, rest, 3.0, request),
            headers={"content-type": "text/event-stream"})
    if model == PIN_MODEL and "SLOWOK" in text and not body.get("stream"):
        await asyncio.sleep(1.0)  # slow, but alive and inside a 3 s cutoff
        return fake_upstream(request)
    if model == PIN_MODEL and "HANGHEADERS" in text and body.get("stream"):
        # The real-world hang shape (found by the scratch-gateway
        # acceptance run, 2026-12-01): the upstream accepts the
        # connection and sends NOTHING — no response headers at all.
        # A MockTransport handler sleeping here delays the Response
        # object itself, i.e. the headers, which is exactly what a
        # wedged upstream does to http.stream()'s entry.
        await asyncio.sleep(6.0)
        return fake_upstream(request)
    return fake_upstream(request)


# ----------------------------------------------------------------------
# taxonomy: the class exists, is model-scoped, and feeds the demotion
# tracker the way a model-scope congested failure does
# ----------------------------------------------------------------------
def test_hang_taxonomy_and_demotion_feed():
    assert "upstream_hang" in FAILURE_CLASSES
    reg = load_registry(SRC / "registry.json")
    entry = next(e for e in reg.entries if e.id == PIN)
    failure = classify_hang(entry)
    assert failure.failure_class == "upstream_hang"
    assert failure.scope == "model"
    assert failure.target == PIN

    tracker = DemotionTracker()
    annotations = tracker.observe(entry=entry, failure=failure,
                                  now=1_000.0)
    assert annotations and annotations[0]["action"] == "would_demote"
    assert annotations[0]["failure_class"] == "upstream_hang"
    assert annotations[0]["scope"] == "model"
    assert annotations[0]["target"] == PIN
    assert tracker.state_for("model", PIN, 1_000.0) == "demoted"
    # Model base cooldown (60 s, the congested model-scope shape):
    # the demotion is bounded and self-healing, never permanent.
    assert annotations[0]["until"] == pytest.approx(1_060.0)


# ----------------------------------------------------------------------
# (a) non-streaming: silence is cut at the cutoff and the NEXT
#     candidate serves — the client never waits out the hang
# ----------------------------------------------------------------------
def test_json_hang_cut_at_cutoff_and_fails_over(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=0.4)
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("HANGJSON please", model=PIN),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 5.0, f"hang cut took {elapsed:.1f}s (wedge was 30s)"
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"].startswith(
        "answer from")
    rec = _last_record(app)
    assert rec.status == 200
    assert rec.model != PIN
    assert {"model": PIN, "reason": "upstream_hang"} in rec.skipped
    assert f"upstream_hang:{PIN}" in rec.signals

    rows = _attempts(app, PIN)
    assert rows and rows[-1]["outcome"] == "failed"
    assert rows[-1]["failure_class"] == "upstream_hang"
    assert rows[-1]["scope"] == "model"
    assert rows[-1]["scope_target"] == PIN
    # The ledger row carries the cutoff + elapsed (issue #35 spec 3).
    assert "ttft_timeout" in (rows[-1]["error_body"] or "")
    assert "elapsed" in (rows[-1]["error_body"] or "")
    # ...and the demotion/cooldown annotation rides the attempt.
    demote = json.loads(rows[-1]["would_demote"] or "[]")
    assert any(a["failure_class"] == "upstream_hang"
               and a["action"] == "would_demote" for a in demote)
    assert app.state.demotions.state_for("model", PIN,
                                         time.time()) == "demoted"
    # The daily failure rollup counts the new class too.
    roll = app.state.store.failure_rollup(0, time.time() + 60)
    assert roll["upstream_hang_total"] == 1
    assert roll["upstream_hang_models"] == [(PIN, 1)]


# ----------------------------------------------------------------------
# (a) streaming: silence before the first line is cut at the TTFT
#     cutoff — even when the v0.8.2 first-chunk knob is looser — and
#     fails over pre-commit; the hanging entry is cooled (v0.8.2)
# ----------------------------------------------------------------------
def test_stream_hang_cut_at_cutoff_and_fails_over(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=0.4,
               stream_first_chunk_timeout_s=5.0)
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("HANGSTREAM please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 2.5, f"stream hang cut took {elapsed:.1f}s"
    assert r.status_code == 200
    assert "Hello" in r.text and "world" in r.text   # sibling served
    assert "stream_interrupted" not in r.text
    rec = _last_record(app)
    assert rec.status == 200
    assert rec.model != PIN
    assert {"model": PIN, "reason": "upstream_hang"} in rec.skipped
    assert f"upstream_hang:{PIN}" in rec.signals

    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "upstream_hang"
    assert rows[-1]["scope"] == "model"
    # A streaming hang is also a streaming abort: the v0.8.2 entry
    # cooldown applies, so a client retry does not re-pick it.
    until = app.state.store.stream_cooldown_until(PIN)
    assert until is not None and until > time.time() + 60


# ----------------------------------------------------------------------
# (a2) streaming, headers shape: the upstream sends no response
#      headers at all — the stream-entry wait itself is inside the
#      TTFT bound, not just the body reads after it
# ----------------------------------------------------------------------
def test_stream_hang_before_headers_cut_at_cutoff(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=0.4,
               stream_first_chunk_timeout_s=5.0)
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("HANGHEADERS please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 4.0, \
        f"headers hang cut took {elapsed:.1f}s (wedge was 6s)"
    assert r.status_code == 200
    assert "Hello" in r.text and "world" in r.text   # sibling served
    rec = _last_record(app)
    assert rec.model != PIN
    assert {"model": PIN, "reason": "upstream_hang"} in rec.skipped
    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "upstream_hang"


# ----------------------------------------------------------------------
# (c) the v0.8.2 first-chunk knob still governs when it is the tighter
#     bound — and a no-first-token timeout through it is the same
#     hang class (it is the same silence)
# ----------------------------------------------------------------------
def test_first_chunk_bound_still_governs_when_tighter(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=30.0,
               stream_first_chunk_timeout_s=0.4,
               stream_stall_timeout_s=5.0)
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("SLOWSTART stream please",
                                       model=PIN, stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 2.5
    assert r.status_code == 200
    assert "Hello" in r.text and "world" in r.text
    rec = _last_record(app)
    assert rec.model != PIN
    assert {"model": PIN, "reason": "upstream_hang"} in rec.skipped
    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "upstream_hang"


# ----------------------------------------------------------------------
# (c) a MID-STREAM stall is not a hang: the inter-chunk bound fires,
#     the committed partial is terminated per ADD-06, and the attempt
#     classifies as a transport failure — unchanged v0.8.2 behaviour
# ----------------------------------------------------------------------
def test_midstream_stall_is_not_classified_as_hang(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=30.0,
               stream_first_chunk_timeout_s=5.0,
               stream_stall_timeout_s=0.4)
    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/v1/chat/completions",
                        json=chat_body("STALL stream please", model=PIN,
                                       stream=True),
                        headers=auth("hermes"))
        elapsed = time.monotonic() - t0
    assert elapsed < 2.5
    assert "AAA" in r.text and "BBB" not in r.text
    assert "stream_interrupted" in r.text
    rec = _last_record(app)
    assert rec.status == 502
    assert f"stream_bound_timeout:{PIN}" in rec.signals
    assert f"upstream_hang:{PIN}" not in rec.signals
    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "transient"


# ----------------------------------------------------------------------
# (d) configurability: the SAME slow-but-alive upstream hangs at a
#     tight cutoff and serves at a generous one — the value is a
#     knob, not a constant; and the default sits in the issue's band
# ----------------------------------------------------------------------
def test_cutoff_is_configurable(tmp_path):
    app = _app(tmp_path / "tight", _handler, ttft_cutoff_s=0.3)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions",
                        json=chat_body("SLOWOK please", model=PIN),
                        headers=auth("hermes"))
    assert r.status_code == 200
    assert _last_record(app).model != PIN     # cut + failed over
    rows = _attempts(app, PIN)
    assert rows and rows[-1]["failure_class"] == "upstream_hang"

    app2 = _app(tmp_path / "loose", _handler, ttft_cutoff_s=3.0)
    with TestClient(app2) as client:
        r2 = client.post("/v1/chat/completions",
                         json=chat_body("SLOWOK please", model=PIN),
                         headers=auth("hermes"))
    assert r2.status_code == 200
    assert _last_record(app2).model == PIN    # served by the slow pick
    rows2 = _attempts(app2, PIN)
    assert rows2 and rows2[-1]["failure_class"] is None


def test_default_cutoff_in_issue_band():
    import gateway
    assert 30.0 <= gateway.TTFT_CUTOFF_S <= 45.0
    cfg = GatewayConfig()
    assert cfg.ttft_cutoff_s == gateway.TTFT_CUTOFF_S


# ----------------------------------------------------------------------
# (d) happy path: a normal fast request records no hang anywhere
# ----------------------------------------------------------------------
def test_happy_path_records_no_hang(tmp_path):
    app = _app(tmp_path, _handler, ttft_cutoff_s=0.4)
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
    assert roll["upstream_hang_total"] == 0
