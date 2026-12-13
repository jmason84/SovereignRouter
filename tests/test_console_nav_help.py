"""Grouped navigation, mobile menu, setup checklist and Help."""
import re

import pytest

from test_console import console, sign_in  # noqa: F401


def test_nav_is_grouped_with_every_page_once(console):
    ui, client, _, _ = console
    sign_in(client)
    text = client.get("/help").text
    nav = text[text.index("<nav"):text.index("</nav>")]
    names = re.findall(r"<span>([A-Za-z ]+)</span>", nav)
    assert names == ["Monitor", "Routing", "Access", "System"]
    links = re.findall(r'<a href="([^"]+)"', nav)
    assert len(links) == len(set(links)) and {"/health", "/clients", "/providers", "/help", "/settings", "/changes"} <= set(links)
    assert 'aria-current="page"' in nav and 'href="/help" aria-current="page"' in nav


def test_every_nav_link_resolves_for_a_signed_in_owner(console):
    ui, client, _, _ = console
    sign_in(client)
    for _, items in ui.NAV_GROUPS:
        for url, _label in items:
            assert client.get(url, follow_redirects=False).status_code not in (404, 405, 500), url


def test_mobile_menu_is_css_only_and_keyboard_reachable(console):
    ui, client, _, _ = console
    sign_in(client)
    text = client.get("/help").text
    assert 'type=checkbox id=menu-toggle' in text and 'for=menu-toggle' in text and "<script" not in text
    assert "nav input.mt,nav .burger{display:none}" in text and "nav .burger{display:inline-block" in text
    assert ".mt:checked~.groups{display:flex}" in text and ".mt:focus-visible+.burger" in text


def test_help_page_needs_sign_in_and_explains_the_system(console):
    ui, client, _, _ = console
    assert client.get("/help", follow_redirects=False).status_code == 303
    sign_in(client)
    text = client.get("/help").text
    for phrase in ("First-run checklist", "Remove a provider", "Alert only", "Sensitive wall", "auth.sqlite"):
        assert phrase in text


def test_setup_card_shows_until_complete(console, monkeypatch):
    ui, client, keys, _ = console
    sign_in(client)
    text = client.get("/").text
    assert "Get set up" in text and "To do" in text and "Save a provider key" in text
    (keys / "groq.key").write_text("setup-test-key-123456\n")
    monkeypatch.setattr(ui, "inventory", lambda name: [{"id": "c1"}] if name == "clients" else [{"id": "m", "provider": "groq", "enabled": True}])
    ui.HEALTH["data"] = {"alert_chain": {"status": "ok"}, "version": "x"}
    ui.HEALTH["at"] = 10**12  # keep the stubbed health
    assert "Get set up" not in client.get("/").text
