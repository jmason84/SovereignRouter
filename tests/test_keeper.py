"""Model keeper: what it may add on its own, and the public-data-only wall."""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for folder in ("console/src", "tools", "src"):
    sys.path.insert(0, str(ROOT / folder))

import gateway  # noqa: E402
import grader  # noqa: E402
import keeper  # noqa: E402
from clients import sha256_hex  # noqa: E402

KEY = "test-client-key"


def listing(ident, **extra):
    return {"id": ident, "configured": False, "input": 0, "output": 0, "context": 32000,
            "capabilities": {}, "modalities": [], **extra}


def entry(ident, **extra):
    return {"id": ident, "provider": "openrouter", "model": ident.split("/", 1)[1],
            "lane": "public-only-free", "quality": {"chat": 5}, "context_tokens": 32000, **extra}


@pytest.fixture(autouse=True)
def offline_tokens(monkeypatch):
    # The test host cannot download the tokenizer and would retry on every request.
    monkeypatch.setattr(gateway, "_encode_len", lambda text: max(1, len(text) // 4))


@pytest.fixture
def files(monkeypatch, tmp_path):
    for name in ("keys", "in", "out", "keeper"):
        (tmp_path / name).mkdir()
    (tmp_path / "keys" / "openrouter.key").write_text("upstream-test-key\n")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"models": [entry("openrouter/old")]}))
    review = tmp_path / "review.json"
    review.write_text(json.dumps({"providers": [{"provider": "openrouter", "base": "https://openrouter.ai/api/v1", "models": [
        listing("vendor/fresh:free"),
        listing("vendor/priced", input=1.0, output=2.0),
        listing("vendor/text-embed:free"),
        listing("openrouter/auto"),
    ]}]}))
    for attribute, value in (("REGISTRY", registry), ("KEY_DIR", tmp_path / "keys"), ("REVIEW", review),
                             ("DATA", tmp_path / "keeper"), ("APPROVALS", tmp_path / "approvals.json"),
                             ("GRADE_IN", tmp_path / "in"), ("GRADE_OUT", tmp_path / "out"), ("PACE", 0)):
        monkeypatch.setattr(keeper, attribute, value)
    return tmp_path


def passing(chat):
    def measure(item, keys, grade=None):
        return {"tooling": 5, "chat": chat, "code": 4, "reasoning": 3, "latency": 900, "spent": 0.0}
    return measure


def models(files):
    return {m["id"]: m for m in json.loads((files / "registry.json").read_text())["models"]}


def test_daily_run_adds_only_passing_free_chat_models(files, monkeypatch):
    monkeypatch.setattr(keeper, "measure", passing(4))
    report = keeper.run_daily(scan=lambda: None, catalog={})
    added = models(files)["openrouter/fresh-free"]
    assert set(models(files)) == {"openrouter/old", "openrouter/fresh-free"}
    assert added["lane"] == "public-only-free" and added["public_data_only"] is True
    assert added["spillway_sensitive_excluded"] is True
    assert added["quality"] == {"chat": 4, "code": 4, "reasoning": 3, "tooling": 5}
    assert added["verified_until"] == (date.today() + timedelta(days=30)).isoformat()
    queue = json.loads((files / "keeper" / "queue.json").read_text())
    assert [c["model"] for c in queue] == ["vendor/priced"]
    assert [r["id"] for r in report["added"]] == ["openrouter/fresh-free"]


def test_a_weak_model_is_not_added_and_not_retried_soon(files, monkeypatch):
    monkeypatch.setattr(keeper, "measure", passing(2))
    keeper.run_daily(scan=lambda: None, catalog={})
    assert set(models(files)) == {"openrouter/old"}
    tested = json.loads((files / "keeper" / "state.json").read_text())["tested"]
    assert tested["openrouter|vendor/fresh:free"]["retry_after"] > date.today().isoformat()


def test_retest_renews_but_keeps_hand_set_scores(files, monkeypatch):
    soon = (date.today() + timedelta(days=3)).isoformat()
    (files / "registry.json").write_text(json.dumps({"models": [entry("openrouter/old", verified_until=soon)]}))
    (files / "review.json").write_text("{}")
    monkeypatch.setattr(keeper, "measure", passing(1))
    keeper.run_daily(scan=lambda: None, catalog={})
    old = models(files)["openrouter/old"]
    assert old["quality"] == {"chat": 5, "tooling": 5} and old.get("enabled", True)
    assert old["verified_until"] > soon


@pytest.mark.parametrize("audit", [{}, {
    "approval_id": "0" * 32, "account": "jordan", "source": "operator_console",
}])
def test_paid_models_wait_for_approval_and_are_tested_once(files, monkeypatch, audit):
    calls = []
    monkeypatch.setattr(keeper, "measure", lambda item, keys, grade=None: calls.append(item["id"]) or
                        {"tooling": 4, "chat": 4, "latency": 1, "spent": 0.1})
    monkeypatch.setattr(keeper, "NEW_FREE_PER_RUN", 0)
    keeper.run_daily(scan=lambda: None, catalog={})
    assert calls == [] and keeper.run_approvals() is None
    (files / "approvals.json").write_text(json.dumps([{"key": "openrouter|vendor/priced", "at": 1, **audit}]))
    keeper.run_approvals()
    keeper.run_approvals()
    assert calls == ["openrouter/priced"]
    added = models(files)["openrouter/priced"]
    assert added["lane"] == "paid" and added["spillway_sensitive_excluded"] is True


def test_measure_uses_a_private_gateway(files, monkeypatch):
    """The real request path, with the upstream provider faked."""
    def upstream(request):
        body = json.loads(request.content)
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "model": body["model"],
                                         "choices": [{"index": 0, "finish_reason": "stop",
                                                      "message": {"role": "assistant", "content": "ready"}}],
                                         "usage": {"prompt_tokens": 3, "completion_tokens": 1}})
    real = gateway.create_app
    monkeypatch.setattr(keeper, "create_app",
                        lambda cfg: real(cfg, upstream_transport=httpx.MockTransport(upstream)))
    seen = {}
    result = keeper.measure(entry("openrouter/new"), keeper.provider_keys(),
                            grader=lambda ident, answers: seen.update(answers) or {"chat": 3})
    assert result["chat"] == 3 and result["tooling"] is not None
    assert {a["outcome"] for a in seen.values()} == {"answered"}


def test_grader_handoff(files, monkeypatch):
    monkeypatch.setattr(grader, "GRADE_IN", files / "in")
    monkeypatch.setattr(grader, "GRADE_OUT", files / "out")
    import threading
    threading.Timer(0.5, grader.grade_pending).start()
    answers = {f"reasoning:{task}": {"outcome": "answered", "text": "no answer line"}
               for task, _ in keeper.quality_battery.tasks_for("reasoning")}
    assert keeper.grade("m/x", answers) == {"reasoning": 1}
    assert not list((files / "in").iterdir())


@pytest.mark.parametrize("data_class,served", [("public", True), ("internal", False)])
def test_public_data_only_entries_never_see_other_requests(tmp_path, data_class, served):
    (tmp_path / "registry.json").write_text(json.dumps({"models": [
        entry("openrouter/new", public_data_only=True)]}))
    (tmp_path / "clients.json").write_text(json.dumps({"clients": [{
        "id": "c", "key_sha256": sha256_hex(KEY), "default_data_class": data_class,
        "lanes": ["public-only-free"]}]}))
    app = gateway.create_app(gateway.GatewayConfig(
        state_dir=tmp_path, registry_path=tmp_path / "registry.json",
        clients_path=tmp_path / "clients.json", provider_keys={"openrouter": "k"},
        registry_watch_seconds=0))
    with TestClient(app) as client:
        for model in ("auto", "openrouter/new"):  # selection and explicit pin
            shadow = client.post("/v1/shadow", headers={"Authorization": f"Bearer {KEY}"},
                                 json={"model": model, "messages": [{"role": "user", "content": "hi"}]}).json()
            assert ("openrouter/new" in json.dumps(shadow.get("candidates"))) is served, shadow
        # A changed file is picked up without a restart; a broken one is ignored.
        (tmp_path / "registry.json").write_text('{"models": [')
        assert "openrouter/new" in client.get("/v1/models").text
        (tmp_path / "registry.json").write_text(json.dumps({"models": [entry("openrouter/second")]}))
        assert "openrouter/second" in client.get("/v1/models").text
