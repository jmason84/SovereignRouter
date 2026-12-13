"""Remove a provider: reversible, confirmed by typing the name, audited, no secret shown.

No live system is touched: the key writer runs on a temp socket with throwaway keys and
the keeper works on a temp registry."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("console/src", "tools", "src"):
    sys.path.insert(0, str(ROOT / folder))
import keeper  # noqa: E402,F401
import keywriter  # noqa: E402
from test_console import ORIGIN, console, post, sign_in  # noqa: E402,F401
from test_keeper import files, models, passing  # noqa: E402,F401

KEY = "removal-test-key-123456"
BASE = "https://api.example-llm.test/v1"


@pytest.fixture
def removal(console, monkeypatch, tmp_path):
    ui, client, keys, data = console
    requests = tmp_path / "wizard.json"
    monkeypatch.setattr(ui, "WIZARD_REQUESTS", requests)
    csrf = sign_in(client)
    return ui, client, keys, requests, csrf


def test_anonymous_users_are_sent_to_sign_in(console):
    _, client, keys, _ = console
    assert client.get("/providers/remove", follow_redirects=False).status_code == 303
    assert post(client, "/providers/remove", {"provider": "groq", "confirm": "groq"}).status_code == 303


def test_the_form_needs_csrf_and_the_exact_name(removal):
    ui, client, keys, requests, csrf = removal
    (keys / "groq.key").write_text(KEY + "\n")
    assert post(client, "/providers/remove", {"csrf": "wrong", "provider": "groq", "confirm": "groq"}).status_code == 403
    reply = post(client, "/providers/remove", {"csrf": csrf, "provider": "groq", "confirm": "gro"})
    assert reply.status_code == 400 and "does not match" in reply.text
    assert (keys / "groq.key").exists() and not requests.exists()
    assert ("key.provider_remove", "groq", 0) in [(r[1], r[2], r[4]) for r in ui.db.execute(
        "SELECT actor,action,target,detail,ok FROM audit")]


def test_removal_takes_the_key_out_of_service_but_keeps_it_for_undo(removal):
    ui, client, keys, requests, csrf = removal
    (keys / "groq.key").write_text(KEY + "\n")
    page = post(client, "/providers/remove", {"csrf": csrf, "provider": "groq", "confirm": "groq"})
    assert page.status_code == 200 and "removed from service" in page.text and KEY not in page.text
    assert not (keys / "groq.key").exists()
    assert (keys / "groq.key.prev").read_text() == KEY + "\n"
    undone = post(client, "/settings/keys/undo", {"csrf": csrf, "provider": "groq"})
    assert undone.status_code == 200 and (keys / "groq.key").read_text() == KEY + "\n"
    actions = [r[0] for r in ui.db.execute("SELECT action FROM audit")]
    assert "key.provider_remove" in actions


def test_enabled_routes_are_queued_to_be_switched_off(removal):
    ui, client, keys, requests, csrf = removal
    (keys / "groq.key").write_text(KEY + "\n")
    page = post(client, "/providers/remove", {"csrf": csrf, "provider": "groq", "confirm": "groq"})
    queued = json.loads(requests.read_text())
    assert [q["op"] for q in queued] == ["remove_provider"] and queued[0]["provider"] == "groq"
    assert "switches off" in page.text and "nothing is deleted" in page.text


def test_custom_provider_definition_is_forgotten_only_when_asked(removal):
    ui, client, keys, requests, csrf = removal
    assert keywriter.handle({"op": "provider_add", "name": "examplellm", "base_url": BASE})["ok"]
    assert keywriter.handle({"op": "save", "provider": "examplellm", "key": KEY})["ok"]
    post(client, "/providers/remove", {"csrf": csrf, "provider": "examplellm", "confirm": "examplellm"})
    assert "examplellm" in json.loads((keys / "providers.json").read_text())["providers"]
    assert not (keys / "examplellm.key").exists()
    post(client, "/providers/remove", {"csrf": csrf, "provider": "examplellm", "confirm": "examplellm", "forget": "1"})
    assert "examplellm" not in json.loads((keys / "providers.json").read_text())["providers"]
    assert KEY not in (keys / "providers.json").read_text()


def test_forget_is_ignored_for_built_in_providers(removal):
    ui, client, keys, requests, csrf = removal
    (keys / "groq.key").write_text(KEY + "\n")
    post(client, "/providers/remove", {"csrf": csrf, "provider": "groq", "confirm": "groq", "forget": "1"})
    assert keywriter.handle({"op": "list"})["ok"]
    assert any(k["provider"] == "groq" for k in keywriter.handle({"op": "list"})["keys"])


def test_unknown_provider_is_refused_and_listing_page_renders(removal):
    ui, client, keys, requests, csrf = removal
    assert post(client, "/providers/remove", {"csrf": csrf, "provider": "../x", "confirm": "../x"}).status_code == 400
    assert keywriter.handle({"op": "provider_remove", "provider": "../x"})["error"] == "unknown_provider"
    text = client.get("/providers/remove").text
    assert "Remove one provider" in text and "Nothing is deleted" in text
    assert "Remove a provider" in client.get("/providers").text


def test_keeper_switches_routes_off_without_deleting(files, monkeypatch):
    (files / "wizard.json").write_text(json.dumps([{"id": "rm1", "at": 5, "op": "remove_provider", "provider": "openrouter"}]))
    monkeypatch.setattr(keeper, "WIZARD", files / "wizard.json")
    before = models(files)
    assert before["openrouter/old"].get("enabled", True) is True
    report = keeper.run_wizard()
    after = models(files)
    assert set(after) == set(before) and after["openrouter/old"]["enabled"] is False
    assert report["removed"] == [{"id": "openrouter", "routes_switched_off": 1}]
    assert list((files / "keeper" / "backups").glob("registry-*.json"))  # backup taken first
    assert keeper.run_wizard() is None  # a request is never run twice


def test_keeper_ignores_removal_of_an_unknown_provider(files, monkeypatch):
    (files / "wizard.json").write_text(json.dumps([{"id": "rm2", "at": 5, "op": "remove_provider", "provider": "no-such-provider"}]))
    monkeypatch.setattr(keeper, "WIZARD", files / "wizard.json")
    report = keeper.run_wizard()
    assert [e["id"] for e in report["errors"]] == ["no-such-provider"]
    assert models(files)["openrouter/old"].get("enabled", True) is True
