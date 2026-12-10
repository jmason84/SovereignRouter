"""Cost-per-success shadow ranking (Phase 0 plan, Job 2).

Shadow only: the ranking reads the live, walled candidate list and logs
what a cost-per-success policy WOULD pick next to ``tier_shadow``. It
never reorders, removes or serves anything.
"""

from __future__ import annotations

import pytest

import tiering
from registry import ModelEntry


def _e(id_, lane="paid", price=0.0, lat=500):
    return ModelEntry(id=id_, provider=id_.split("/")[0], model=id_, lane=lane,
                      quality={"chat": 4, "code": 4, "tooling": 4},
                      context_tokens=128000, input_usd_per_million=price,
                      output_usd_per_million=price, latency_p50_ms=lat,
                      supports_tools=True)


def _st(n, errors):
    return {"samples": n, "errors": errors, "rate": errors / n if n else 0.0}


def _rank(cands, stats, **kw):
    return tiering.rank_cps(cands, has_images=False, est_tokens=1000,
                            max_tokens=500, tool_stats=stats, **kw)


def test_wilson_lower_known_values():
    assert tiering.wilson_lower(0, 0) == 0.0
    assert tiering.wilson_lower(95, 100) == pytest.approx(0.888, abs=0.002)
    # the same 90% rate is far less trustworthy on 10 samples than on 1000
    assert tiering.wilson_lower(9, 10) < 0.6 < tiering.wilson_lower(900, 1000)


def test_thin_sample_cannot_beat_thick_sample():
    thick = _e("a/thick")
    thin = _e("b/thin")
    stats = {"a/thick": _st(300, 6), "b/thin": _st(10, 0)}   # thin: 100% on 10
    r = _rank([thin, thick], stats)
    assert [x.entry.id for x in r] == ["a/thick", "b/thin"]
    assert r[0].group == 0 and r[1].group == 1


def test_free_with_poor_record_ranks_behind_proven_paid():
    free_bad = _e("f/free", lane="public-only-free")             # $0, 60% success
    paid_good = _e("p/paid", price=0.10)                         # $0.10/M, 98%
    stats = {"f/free": _st(200, 80), "p/paid": _st(200, 4)}
    r = _rank([free_bad, paid_good], stats)
    assert r[0].entry.id == "p/paid"
    assert r[1].group == 2            # proven, below the floor


def test_free_with_good_record_beats_paid():
    free_good = _e("f/free", lane="public-only-free")
    paid_good = _e("p/paid", price=0.10)
    stats = {"f/free": _st(200, 4), "p/paid": _st(200, 2)}
    r = _rank([paid_good, free_good], stats)
    assert r[0].entry.id == "f/free"


def test_cheaper_per_success_wins_among_clearing_entries():
    cheap = _e("c/cheap", price=0.05)
    dear = _e("d/dear", price=0.50)
    stats = {"c/cheap": _st(300, 6), "d/dear": _st(300, 3)}
    assert _rank([dear, cheap], stats)[0].entry.id == "c/cheap"


def test_unproven_keeps_live_order_and_nothing_is_dropped():
    a, b, c = _e("a/x"), _e("b/x"), _e("c/x")
    r = _rank([a, b, c], {})
    assert [x.entry.id for x in r] == ["a/x", "b/x", "c/x"]
    assert all(x.group == 1 for x in r)
    assert len(_rank([a, b, c], None)) == 3


def test_vision_filter_matches_tier_ranker():
    t = _e("t/text")
    out = tiering.rank_cps([t], has_images=True, est_tokens=1, max_tokens=2,
                           tool_stats=None)
    assert out == []


def test_decide_non_tool_turn_reports_no_outcome_data():
    d = tiering.decide([_e("a/x")], task_class="chat", has_tools=False,
                       has_images=False, json_mode=False,
                       quality_fn=lambda e, tc, t: 4, est_tokens=100,
                       max_tokens=100, classifier_confidence=0.9)
    assert d.to_dict()["cps"] == {"reason": "no_outcome_data_non_tool_turn"}


def test_decide_tool_turn_cps_block_and_live_unchanged():
    live_first = _e("a/live", lane="public-only-free")
    better = _e("b/better", price=0.05)
    stats = {"a/live": _st(100, 40), "b/better": _st(100, 2)}
    cands = [live_first, better]
    d = tiering.decide(cands, task_class="code", has_tools=True,
                       has_images=False, json_mode=False,
                       quality_fn=lambda e, tc, t: 4, est_tokens=100,
                       max_tokens=100, classifier_confidence=0.9,
                       tool_stats=stats).to_dict()
    assert cands == [live_first, better]          # input list not reordered
    assert d["live_pick"] == "a/live"
    assert d["cps"]["pick"] == "b/better"
    assert d["cps"]["agree"] is False and d["cps"]["proven"] is True
    assert d["cps"]["top"][0]["model"] == "b/better"


# ----------------------------------------------------------------------
# gateway: route row carries the cps block, routing is untouched
# ----------------------------------------------------------------------
import json  # noqa: E402

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from conftest import auth, chat_body  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402

TOOLS = [{"type": "function", "function": {
    "name": "read_file", "description": "read a file",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                   "required": ["path"]}}}]


def _ok(model, body, n):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                  "total_tokens": 12}})


def test_route_row_has_cps_block_and_routing_identical(tmp_path):
    served = {}
    for on in (True, False):
        d = tmp_path / ("on" if on else "off")
        d.mkdir()
        app, calls = build_recording_app(d, _ok)
        app.state.cfg.tier_shadow = on
        with TestClient(app) as client:
            r = client.post("/v1/chat/completions",
                            json=chat_body("read the config file", tools=TOOLS),
                            headers=auth("hermes"))
            assert r.status_code == 200
            rec = app.state.telemetry.recent(0)[-1]
            row = json.loads(rec.to_json())
        served[on] = (r.headers.get("X-Sovereign-Model"),
                      [c["model"] for c in calls])
        if on:
            cps = row["tier_shadow"]["cps"]
            assert "pick" in cps and "top" in cps and "agree" in cps
        else:
            assert rec.tier_shadow is None
    assert served[True] == served[False]
