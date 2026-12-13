"""Keeper 429 handling (owner-approved fix, 2026-12-13).

A probe 429 is congestion, not evidence about the model: retry with
backoff honoring Retry-After, pace per provider across models, order
daily-reset providers first, and record a still-429 model as
quota-blocked/inconclusive rather than unreachable.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("console/src", "tools", "src"):
    sys.path.insert(0, str(ROOT / folder))

import keeper  # noqa: E402


class FakeResponse:
    def __init__(self, status, headers=None):
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        if self.status_code == 200:
            return {"choices": [{"message": {"content": "ready"}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        return {"error": {"message": "rate limited"}}


class FakeClient:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def post(self, path, json=None, headers=None):
        self.calls += 1
        status = self.statuses.pop(0) if self.statuses else 200
        if isinstance(status, tuple):
            return FakeResponse(status[0], status[1])
        return FakeResponse(status)


def route(statuses, provider="cloudflare", monkeypatch=None):
    entry = {"id": f"{provider}/m", "provider": provider, "model": "m",
             "input_usd_per_million": 0, "output_usd_per_million": 0}
    return keeper.Route(FakeClient(statuses), "k", entry)


def test_probe_429_retries_with_backoff_then_answers(monkeypatch):
    sleeps = []
    monkeypatch.setattr(keeper.time, "sleep", sleeps.append)
    monkeypatch.setattr(keeper, "PACE", 0)
    r = route([429, 429, 200])
    result = r.post([{"role": "user", "content": "ready"}])
    assert result["error"] is None
    assert r.client.calls == 3
    assert sleeps == [60.0, 300.0]


def test_probe_429_honors_retry_after(monkeypatch):
    sleeps = []
    monkeypatch.setattr(keeper.time, "sleep", sleeps.append)
    monkeypatch.setattr(keeper, "PACE", 0)
    r = route([(429, {"retry-after": "120"}), 200])
    assert r.post([{"role": "user", "content": "ready"}])["error"] is None
    assert sleeps == [120.0]


def test_probe_429_after_retries_is_quota_blocked(monkeypatch):
    monkeypatch.setattr(keeper.time, "sleep", lambda s: None)
    monkeypatch.setattr(keeper, "PACE", 0)
    r = route([429, 429, 429])
    result = r.post([{"role": "user", "content": "ready"}])
    assert result["error"] == "http_429"
    assert r.client.calls == 3  # bounded: 1 probe + 2 retries


def test_pacing_is_per_provider_across_models(monkeypatch):
    sleeps = []
    monkeypatch.setattr(keeper.time, "sleep", sleeps.append)
    monkeypatch.setattr(keeper, "PACE", 10.0)
    keeper._PROVIDER_LAST_PROBE.clear()
    first = route([200], provider="kilo")
    first.post([{"role": "user", "content": "ready"}])
    second = route([200], provider="kilo")  # different model, same provider
    second.post([{"role": "user", "content": "ready"}])
    assert sleeps and sleeps[-1] > 9.0  # waited out the provider pace
    other = route([200], provider="nvidia")
    sleeps.clear()
    other.post([{"role": "user", "content": "ready"}])
    assert sleeps == []  # other providers are not paced by kilo


def test_daily_reset_providers_retest_first():
    models = [
        {"id": "groq/a", "provider": "groq", "model": "a", "enabled": True,
         "verified_until": "2026-12-14"},
        {"id": "openrouter/b", "provider": "openrouter", "model": "b",
         "enabled": True, "verified_until": "2026-12-20"},
        {"id": "cloudflare/c", "provider": "cloudflare", "model": "c",
         "enabled": True, "verified_until": "2026-12-20"},
    ]
    due = keeper.due_for_retest(models, "2026-12-13")
    assert [m["id"] for m in due] == ["cloudflare/c", "openrouter/b", "groq/a"]


def test_run_at_is_utc_just_after_midnight():
    assert keeper.RUN_AT_UTC == "00:10"
    assert keeper.DAILY_RESET_PROVIDERS[0] == "cloudflare"
