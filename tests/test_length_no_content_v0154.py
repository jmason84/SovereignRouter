"""v0.15.4: retry-all on length_no_content, attempt-ledger class,
requested_max_tokens in the routes ledger.

Evidence (owner order 2026-12-22): Dec 18-22 n8n ledger, 127
length_no_content escalation rows; top offender
openrouter/nemotron-3.5-lightning-free (55) carried no registry
`reasoning` flag, so the doubled-budget same-model retry never
fired for it (66/127 rows flag-missing). The failed attempt also
logged as a clean serve, so demotion never rested repeat offenders.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

from conftest import auth  # noqa: E402
from test_fixpass import build_recording_app  # noqa: E402


def _entry(id_, model, price, quality):
    # deliberately NO reasoning flag — the Dec 16 flag-gap shape
    return {"id": id_, "provider": "deepinfra", "model": model,
            "base_url": "https://bench.invalid/deepinfra/v1",
            "lane": "paid", "quality": quality,
            "context_tokens": 262144,
            "input_usd_per_million": price,
            "output_usd_per_million": price,
            "latency_p50_ms": 500, "limits": {},
            "verified_until": "2027-06-01", "supports_tools": True,
            "sensitive_cleared": True}


BURNER = _entry("deepinfra/burner", "burner", 0.01,
                {"chat": 4, "code": 4, "infra": 4, "long-context": 4,
                 "reasoning": 4})
BACKUP = _entry("deepinfra/backup", "backup", 0.10,
                {"chat": 5, "code": 5, "infra": 5, "long-context": 5,
                 "reasoning": 5, "tooling": 5})


def _bench(tmp_path, entries):
    p = tmp_path / "bench.json"
    p.write_text(json.dumps({"version": 1, "models": entries}))
    return p


def _resp(model, content, finish="stop"):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": finish,
                     "message": {"role": "assistant",
                                 "content": content}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10,
                  "total_tokens": 110}})


def _post(client, max_tokens=900):
    body = {"model": "auto", "max_tokens": max_tokens,
            "messages": [{"role": "user",
                          "content": "score this draft 1-10"}]}
    return client.post("/v1/chat/completions", json=body,
                       headers=auth("n8n"))


def _record(app):
    return app.state.telemetry.recent(0)[-1]


def test_unflagged_length_no_content_retries_same_model(tmp_path):
    seen = {"burner": 0}

    def handler(model, body, n):
        if model == "burner":
            seen["burner"] += 1
            if seen["burner"] == 1:
                return _resp(model, "", finish="length")
        return _resp(model, f"answer {model}")

    app, calls = build_recording_app(
        tmp_path, handler, registry_path=_bench(tmp_path, [BURNER, BACKUP]))
    with TestClient(app) as client:
        r = _post(client, max_tokens=900)
    assert r.status_code == 200, r.text
    assert r.headers["X-Sovereign-Model"] == "deepinfra/burner"
    assert r.headers["X-Sovereign-Escalated"] == "false"
    burner_calls = [c for c in calls if c["model"] == "burner"]
    assert len(burner_calls) == 2
    assert burner_calls[0]["max_tokens"] == 900
    assert burner_calls[1]["max_tokens"] == 1800  # doubled budget
    rec = _record(app)
    assert rec.requested_max_tokens == 900
    assert any(s.startswith("same_model_retry:deepinfra/burner")
               for s in rec.signals)


def test_length_no_content_attempt_class_recorded(tmp_path):
    seen = {"burner": 0}

    def handler(model, body, n):
        if model == "burner":
            seen["burner"] += 1
            if seen["burner"] == 1:
                return _resp(model, "", finish="length")
        return _resp(model, f"answer {model}")

    app, calls = build_recording_app(
        tmp_path, handler, registry_path=_bench(tmp_path, [BURNER, BACKUP]))
    with TestClient(app) as client:
        r = _post(client)
    assert r.status_code == 200, r.text
    rows = app.state.store.attempts_since(0)
    classes = [(row["model_id"], row["failure_class"]) for row in rows]
    assert ("deepinfra/burner", "length_no_content") in classes
    # the successful retry closes the demotion the failure opened
    assert app.state.demotions.state_for(
        "model", "deepinfra/burner", rows[-1]["ts"]) == "closed"


def test_second_length_failure_escalates_with_class(tmp_path):
    def handler(model, body, n):
        if model == "burner":
            return _resp(model, "", finish="length")
        return _resp(model, f"answer {model}")

    app, calls = build_recording_app(
        tmp_path, handler, registry_path=_bench(tmp_path, [BURNER, BACKUP]))
    with TestClient(app) as client:
        r = _post(client, max_tokens=900)
    assert r.status_code == 200, r.text
    assert r.headers["X-Sovereign-Escalated"] == "true"
    assert r.headers["X-Sovereign-Model"] == "deepinfra/backup"
    assert len([c for c in calls if c["model"] == "burner"]) == 2
    rec = _record(app)
    assert "length_no_content" in rec.escalation_reasons
    assert rec.requested_max_tokens == 900
    rows = app.state.store.attempts_since(0)
    burner_classes = [row["failure_class"] for row in rows
                      if row["model_id"] == "deepinfra/burner"]
    assert burner_classes == ["length_no_content", "length_no_content"]


def test_requested_max_tokens_none_when_omitted(tmp_path):
    app, calls = build_recording_app(
        tmp_path, lambda m, b, n: _resp(m, f"answer {m}"),
        registry_path=_bench(tmp_path, [BURNER]))
    with TestClient(app) as client:
        r = client.post(
            "/v1/chat/completions",
            json={"model": "auto",
                  "messages": [{"role": "user", "content": "hello"}]},
            headers=auth("n8n"))
    assert r.status_code == 200, r.text
    assert _record(app).requested_max_tokens is None
