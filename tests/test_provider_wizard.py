"""Provider wizard: custom OpenAI-compatible providers, the model tick-list, and test-and-add.

Side effects are off throughout: provider listings are faked, no network is used,
keys are throwaway strings, and the keeper's tests are replaced by a fake measure.
"""
import json
import stat
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("console/src", "tools", "src"):
    sys.path.insert(0, str(ROOT / folder))
import keeper  # noqa: E402,F401
import keywriter  # noqa: E402
import providers  # noqa: E402
from test_console import ORIGIN, console, post, sign_in  # noqa: E402,F401
from test_keeper import files, models, offline_tokens, passing  # noqa: E402,F401

KEY = "wizard-test-key-123456"
BASE = "https://api.example-llm.test/v1"
LISTING = [
    {"id": "alpha-free", "pricing": {"prompt": "0", "completion": "0"}, "context_length": 32000},
    {"id": "beta-paid", "pricing": {"prompt": "0.000001", "completion": "0.000002"}, "context_length": 64000},
    {"id": "gamma-noprice"},
    {"id": "text-embedding-small", "pricing": {"prompt": "0.0000001", "completion": "0"}},
    {"id": "delta-free", "pricing": {"prompt": "0", "completion": "0"}},
]


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr(providers.socket, "getaddrinfo",
                        lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])


@pytest.fixture
def wizard(console, monkeypatch, tmp_path):
    ui, client, keys, data = console
    requests = tmp_path / "wizard.json"
    monkeypatch.setattr(ui, "WIZARD_REQUESTS", requests)
    calls = []

    def fake_probe(base, key):
        calls.append((base, key))
        return providers.parse_models(json.dumps({"data": LISTING}))
    monkeypatch.setattr(ui, "probe_models", fake_probe)
    csrf = sign_in(client)
    return ui, client, keys, requests, calls, csrf


def start(client, csrf, **extra):
    fields = {"csrf": csrf, "provider": "__custom__", "name": "examplellm", "base_url": BASE, "key": KEY}
    return post(client, "/providers/wizard/probe", {**fields, **extra})


def open_models(client, csrf, **extra):
    reply = start(client, csrf, **extra)
    assert reply.status_code == 303, reply.text
    return reply.headers["location"], client.get(reply.headers["location"]).text


# ---- URL and name rules
@pytest.mark.parametrize("url,ok", [
    ("https://api.example.com/v1", True), ("https://api.example.com/v1/", True),
    ("https://api.example.com:443/v1", True), ("http://api.example.com/v1", False),
    ("https://user:pw@api.example.com/v1", False), ("https://api.example.com/v1?x=1", False),
    ("https://api.example.com:8443/v1", False), ("https://localhost/v1", False),
    ("https://127.0.0.1/v1", False), ("https://10.0.0.5/v1", False), ("https://192.168.0.28/v1", False),
    ("https://169.254.169.254/latest", False), ("https://[::1]/v1", False), ("https://router.internal/v1", False),
    ("https://intranet/v1", False), ("ftp://api.example.com/v1", False), ("", False), (None, False),
])
def test_base_url_rules(url, ok):
    assert (providers.check_base_url(url, resolve=False) is not None) is ok


def test_a_host_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(providers.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.1.2.3", 443))])
    assert providers.check_base_url("https://sneaky.example.com/v1") is None
    assert providers.check_base_url("https://sneaky.example.com/v1", resolve=False) is not None


def test_provider_names():
    assert all(providers.valid_name(n) for n in ("examplellm", "my-gpu-box", "a1b"))
    assert not any(providers.valid_name(n) for n in ("", "ab", "Upper", "1abc", "has space", "../x", "x" * 40, None))


# ---- key writer: no 24-provider limit
def test_any_number_of_custom_providers(tmp_path, monkeypatch):
    monkeypatch.setattr(keywriter, "KEY_DIR", tmp_path)
    builtin = len(providers.BUILTIN)
    for n in range(60):
        reply = keywriter.handle({"op": "provider_add", "name": f"custom-{n:03d}", "base_url": f"https://h{n}.example.com/v1"})
        assert reply["ok"], reply
    listed = keywriter.handle({"op": "list"})["keys"]
    assert len(listed) == builtin + 60 and sum(1 for k in listed if k.get("custom")) == 60
    assert keywriter.handle({"op": "save", "provider": "custom-042", "key": KEY})["ok"]
    assert (tmp_path / "custom-042.key").read_text() == KEY + "\n"
    assert stat.S_IMODE((tmp_path / "providers.json").stat().st_mode) == 0o600
    assert KEY not in (tmp_path / "providers.json").read_text()


def test_provider_definitions_are_validated(tmp_path, monkeypatch):
    monkeypatch.setattr(keywriter, "KEY_DIR", tmp_path)
    add = lambda **m: keywriter.handle({"op": "provider_add", **m})
    assert add(name="groq", base_url=BASE)["error"] == "invalid_provider_name"
    assert add(name="../evil", base_url=BASE)["error"] == "invalid_provider_name"
    assert add(name="goodname", base_url="http://x.example.com/v1")["error"] == "invalid_base_url"
    assert add(name="goodname", base_url="https://10.0.0.1/v1")["error"] == "invalid_base_url"
    assert add(name="goodname", base_url=BASE)["ok"]
    assert add(name="goodname", base_url=BASE)["ok"]  # same definition again is fine
    assert add(name="goodname", base_url="https://other.example.com/v1")["error"] == "provider_exists"
    assert keywriter.handle({"op": "save", "provider": "never-added", "key": KEY})["error"] == "unknown_provider"


def test_a_hand_edited_file_cannot_smuggle_an_unsafe_provider(tmp_path):
    (tmp_path / "providers.json").write_text(json.dumps({"providers": {
        "okname": {"base_url": BASE}, "groq": {"base_url": BASE}, "../x": {"base_url": BASE},
        "internal": {"base_url": "https://10.0.0.1/v1"}, "plain": {"base_url": "http://a.example.com/v1"}}}))
    assert set(providers.load_custom(tmp_path)) == {"okname"}


# ---- console flow
def test_anonymous_users_are_sent_to_sign_in(console):
    _, client, keys, _ = console
    for path in ("/providers/wizard", "/providers/wizard/models?t=x"):
        assert client.get(path, follow_redirects=False).status_code == 303
    for path in ("/providers/wizard/probe", "/providers/wizard/review", "/providers/wizard/add"):
        assert post(client, path, {"provider": "groq", "key": KEY}).status_code == 303
    assert not list(keys.iterdir())


def test_forms_need_the_csrf_token(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    assert start(client, "wrong").status_code == 403
    assert not calls and not list(keys.iterdir())


def test_custom_provider_end_to_end_never_exposes_the_key(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    reply = start(client, csrf)
    assert reply.status_code == 303 and KEY not in reply.text and KEY not in reply.headers["location"]
    assert calls == [(BASE, KEY)]
    assert (keys / "examplellm.key").read_text() == KEY + "\n"
    assert stat.S_IMODE((keys / "examplellm.key").stat().st_mode) == 0o600
    url = reply.headers["location"]
    listing = client.get(url).text
    assert KEY not in listing
    for ident in ("alpha-free", "beta-paid", "gamma-noprice", "delta-free", "text-embedding-small"):
        assert ident in listing
    assert 'aria-label="Add text-embedding-small"' not in listing and "embedding" in listing  # not a chat model
    assert 'aria-label="Add beta-paid"' in listing
    token = url.split("t=")[1]
    ids = {m["id"]: i for i, m in enumerate(ui.wizard_sessions[token]["models"])}

    review = post(client, "/providers/wizard/review", {"csrf": csrf, "t": token, "action": "review",
                                                      "lane": "auto", f"s{ids['alpha-free']}": "1", f"s{ids['beta-paid']}": "1"})
    assert review.status_code == 200 and KEY not in review.text
    assert "public-only-free" in review.text and "paid" in review.text
    assert "$0.1060" in review.text  # beta-paid: 90k tokens in at $1/M plus 8k out at $2/M
    assert not requests.exists()

    added = post(client, "/providers/wizard/add", {"csrf": csrf, "t": token, "lane": "auto",
                                                  f"s{ids['alpha-free']}": "1", f"s{ids['beta-paid']}": "1"})
    assert added.status_code == 200 and "2 models queued" in added.text
    queued = json.loads(requests.read_text())
    assert len(queued) == 1 and queued[0]["provider"] == "examplellm"
    assert {m["model"]: m["free"] for m in queued[0]["models"]} == {"alpha-free": True, "beta-paid": False}
    paid = next(m for m in queued[0]["models"] if m["model"] == "beta-paid")
    assert (paid["input"], paid["output"]) == (1.0, 2.0)
    assert BASE not in requests.read_text() and KEY not in requests.read_text()  # the keeper looks the base up itself


def test_wizard_changes_are_in_the_audit_log_without_the_key(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    url, _ = open_models(client, csrf)
    token = url.split("t=")[1]
    post(client, "/providers/wizard/add", {"csrf": csrf, "t": token, "action": "allfree"})
    rows = ui.db.execute("SELECT action,target,detail,ok FROM audit WHERE action LIKE 'key.%' OR action LIKE 'models.%'").fetchall()
    assert {r[0] for r in rows} >= {"key.provider_add", "key.save", "models.wizard_queue"}
    assert all(r[1] == "examplellm" and r[3] == 1 for r in rows) and KEY not in repr(rows)
    assert "alpha-free" in next(r[2] for r in rows if r[0] == "models.wizard_queue")


def test_review_cost_is_the_keepers_estimate(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    url, _ = open_models(client, csrf)
    token = url.split("t=")[1]
    i = next(n for n, m in enumerate(ui.wizard_sessions[token]["models"]) if m["id"] == "beta-paid")
    review = post(client, "/providers/wizard/review", {"csrf": csrf, "t": token, "action": "review", f"s{i}": "1"}).text
    expected = (1.0 * 90_000 + 2.0 * 8_000) / 1e6
    assert f"${expected:.4f}" in review


def test_unpriced_paid_model_needs_a_price(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    url, _ = open_models(client, csrf)
    token = url.split("t=")[1]
    i = next(n for n, m in enumerate(ui.wizard_sessions[token]["models"]) if m["id"] == "gamma-noprice")
    base = {"csrf": csrf, "t": token, "action": "review", "lane": "auto", f"s{i}": "1"}
    refused = post(client, "/providers/wizard/review", base)
    assert refused.status_code == 400 and "No usable price" in refused.text
    priced = post(client, "/providers/wizard/review", {**base, "fallback_input": "0.5", "fallback_output": "1.5"})
    assert priced.status_code == 200 and "paid" in priced.text
    free = post(client, "/providers/wizard/review", {**base, "lane": "free"})
    assert free.status_code == 200 and "public-only-free" in free.text


def test_tick_all_free_and_chat_only(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    url, _ = open_models(client, csrf)
    token = url.split("t=")[1]
    post(client, "/providers/wizard/add", {"csrf": csrf, "t": token, "action": "allfree"})
    queued = json.loads(requests.read_text())[0]["models"]
    assert sorted(m["model"] for m in queued) == ["alpha-free", "delta-free"]
    assert all(m["free"] and m["input"] == 0 for m in queued)


def test_a_forged_selection_cannot_add_other_models_or_use_another_session(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    url, _ = open_models(client, csrf)
    token = url.split("t=")[1]
    emb = next(n for n, m in enumerate(ui.wizard_sessions[token]["models"]) if m["id"] == "text-embedding-small")
    refused = post(client, "/providers/wizard/add", {"csrf": csrf, "t": token, "action": "review", f"s{emb}": "1", "s999": "1"})
    assert refused.status_code == 400 and not requests.exists()
    assert post(client, "/providers/wizard/add", {"csrf": csrf, "t": "nope", "s0": "1"}).status_code == 404
    assert ui.wizard_get("another-session", token) is None


def test_a_failed_probe_saves_nothing(wizard):
    ui, client, keys, requests, calls, csrf = wizard

    def reject(base, key):
        raise HTTPError(base, 401, "no", {}, None)
    ui.probe_models = reject
    reply = start(client, csrf)
    assert reply.status_code == 502 and "rejected the key" in reply.text and KEY not in reply.text
    assert not list(keys.iterdir())


def test_unsafe_custom_urls_never_reach_the_network(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    for url in ("http://api.example-llm.test/v1", "https://127.0.0.1/v1", "https://169.254.169.254/latest",
                "https://u:p@api.example-llm.test/v1"):
        assert start(client, csrf, base_url=url).status_code == 400, url
    assert not calls and not list(keys.iterdir())


def test_preset_provider_uses_its_known_base(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    reply = post(client, "/providers/wizard/probe", {"csrf": csrf, "provider": "mistral", "key": KEY})
    assert reply.status_code == 303 and calls == [("https://api.mistral.ai/v1", KEY)]
    assert (keys / "mistral.key").exists()


def test_wizard_page_lists_presets_and_custom(wizard):
    ui, client, keys, requests, calls, csrf = wizard
    start(client, csrf)
    page = client.get("/providers/wizard").text
    assert "Custom OpenAI-compatible provider" in page and "examplellm (custom)" in page and ">mistral<" in page
    assert KEY not in page


# ---- keeper: test and add
def wizard_request(files, monkeypatch, **extra):
    monkeypatch.setattr(keeper, "WIZARD", files / "wizard.json")
    request = {"id": "r1", "at": 1, "provider": "examplellm", "models": [
        {"model": "good-free", "free": True, "input": 0, "output": 0, "context": 32000, "reasoning": False},
        {"model": "weak-free", "free": True, "input": 0, "output": 0, "context": 32000, "reasoning": False},
        {"model": "good-paid", "free": False, "input": 1.0, "output": 2.0, "context": 64000, "reasoning": True},
        {"model": "unpriced", "free": False, "input": None, "output": None, "context": None, "reasoning": False}],
        **extra}
    (files / "wizard.json").write_text(json.dumps([request]))
    (files / "keys" / "providers.json").write_text(json.dumps({"providers": {"examplellm": {"base_url": BASE}}}))
    (files / "keys" / "examplellm.key").write_text(KEY + "\n")


def test_keeper_tests_and_adds_wizard_models(files, monkeypatch):
    wizard_request(files, monkeypatch, base_url="https://evil.example.com/v1")
    tested = []

    def measure(entry, keys, grade=None):
        tested.append(entry["id"])
        return {"tooling": 4, "chat": 2 if "weak" in entry["id"] else 4, "code": 4, "reasoning": 3, "latency": 800, "spent": 0.0}
    monkeypatch.setattr(keeper, "measure", measure)
    report = keeper.run_wizard()
    assert tested == ["examplellm/good-free", "examplellm/weak-free", "examplellm/good-paid"]
    added = models(files)
    assert set(added) >= {"examplellm/good-free", "examplellm/good-paid"} and "examplellm/weak-free" not in added
    assert [r["id"] for r in report["rejected"]] == ["examplellm/weak-free"]
    assert [r["id"] for r in report["skipped"]] == ["examplellm/unpriced"]
    free, paid = added["examplellm/good-free"], added["examplellm/good-paid"]
    for entry in (free, paid):  # the sensitive wall: never cleared, never spilled to
        assert entry["base_url"] == BASE and entry["sensitive_cleared"] is False
        assert entry["spillway_sensitive_excluded"] is True and entry["enabled"] is True
    assert free["lane"] == "public-only-free" and free["public_data_only"] is True
    assert paid["lane"] == "paid" and paid["public_data_only"] is False
    assert (paid["input_usd_per_million"], paid["output_usd_per_million"]) == (1.0, 2.0)
    assert keeper.run_wizard() is None and len(tested) == 3  # a request is never paid for twice
    assert KEY not in json.dumps(report) and KEY not in (files / "keeper" / "last-wizard.json").read_text()


def test_keeper_ignores_what_a_request_cannot_vouch_for(files, monkeypatch):
    wizard_request(files, monkeypatch)
    requests = json.loads((files / "wizard.json").read_text())
    requests += [
        {"id": "r2", "at": 1, "provider": "no-such-provider", "models": [{"model": "x", "free": True}]},
        {"id": "r3", "at": 1, "provider": "mistral", "models": [{"model": "x", "free": True}]},  # no key saved
        {"id": "r4", "at": 1, "provider": "examplellm", "models": [{"model": "old", "free": True}]}]
    (files / "wizard.json").write_text(json.dumps(requests))
    monkeypatch.setattr(keeper, "measure", passing(4))
    report = keeper.run_wizard()
    reasons = {r["id"]: r["why"] for r in report["skipped"]}
    assert reasons["mistral"] == "no provider key"
    assert [e["id"] for e in report["errors"]] == ["no-such-provider"]
    assert "examplellm/unpriced" in reasons
    assert "no-such-provider/x" not in models(files) and "mistral/x" not in models(files)


def test_keeper_skips_models_already_registered(files, monkeypatch):
    wizard_request(files, monkeypatch)
    entry = json.loads(keeper.REGISTRY.read_text())
    entry["models"].append({"id": "examplellm/good-free", "provider": "examplellm", "model": "good-free",
                            "lane": "paid", "quality": {"chat": 5}, "context_tokens": 1, "base_url": BASE})
    keeper.REGISTRY.write_text(json.dumps(entry))
    tested = []
    monkeypatch.setattr(keeper, "measure", lambda e, k, g=None: tested.append(e["model"]) or
                        {"tooling": 4, "chat": 4, "latency": 1, "spent": 0.0})
    report = keeper.run_wizard()
    assert "good-free" not in tested
    assert any(r["why"] == "already in the registry" for r in report["skipped"])
