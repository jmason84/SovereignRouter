"""Wizard probe-progress panel and capability badges. Server-rendered, no scripts, no live router."""
from __future__ import annotations

from test_console import console, sign_in  # noqa: F401
from test_provider_wizard import open_models, public_dns, wizard  # noqa: F401

REFRESH = '<meta http-equiv="refresh" content="5">'


def route(model, provider="examplellm", **probe):
    return {"id": model, "model": model, "provider": provider, "probe": probe}


def test_probe_status_shape(wizard):
    _, client, _, _, _, csrf = wizard
    idle = client.get("/providers/wizard/probe-status").json()
    assert idle == {"status": "idle", "queue": 0, "total": 0, "pending": 0, "completed": 0, "progress": 0.0}
    open_models(client, csrf)
    active = client.get("/providers/wizard/probe-status").json()
    assert set(active) == set(idle)
    assert active["status"] == "active" and active["total"] == active["pending"] == 5


def test_tick_page_shows_progress_without_reloading_the_form(wizard):
    _, client, _, _, _, csrf = wizard
    _, text = open_models(client, csrf)
    assert "id=probe-progress" in text and "Total models queued: <b>5</b>" in text
    assert "watch=1" in text and "name=s0" in text
    assert REFRESH not in text and "<script" not in text


def test_watch_view_refreshes_and_has_no_tick_form(wizard):
    _, client, _, _, _, csrf = wizard
    location, _ = open_models(client, csrf)
    text = client.get(location + "&watch=1").text
    assert REFRESH in text and "id=probe-progress" in text
    assert "type=checkbox name=s" not in text and "<script" not in text


def test_empty_queue_degrades_and_stops_refreshing(wizard, monkeypatch):
    ui, client, _, _, _, csrf = wizard
    monkeypatch.setattr(ui, "probe_models", lambda base, key: [])
    location, text = open_models(client, csrf)
    assert "No probes running." in text and "watch=1" not in text
    assert REFRESH not in client.get(location + "&watch=1").text


def test_models_page_badges(console, monkeypatch):
    ui, client, _, _ = console
    rows = [route("good-one", tool_call_ok=True, slow_dribbler=True),
            route("leaky-one", tool_call_ok=False, reasoning_leak=True),
            route("<plain>")]
    sign_in(client)
    monkeypatch.setattr(ui, "inventory", lambda name: rows)
    text = client.get("/models").text
    cells = {name: text.split(f"<td>{name}", 1)[1].split("</td>", 1)[0]
             for name in ("good-one", "leaky-one", "&lt;plain&gt;")}
    assert ui.BADGE_TOOL_PROVEN in cells["good-one"] and ui.BADGE_SLOW_DRIBBLER in cells["good-one"]
    assert ui.BADGE_REASONING_LEAK in cells["leaky-one"] and ui.BADGE_TOOL_PROVEN not in cells["leaky-one"]
    assert cells["&lt;plain&gt;"] == ""


def test_tick_list_badges_on_added_models(wizard, monkeypatch):
    ui, client, _, _, _, csrf = wizard
    monkeypatch.setattr(ui, "inventory", lambda name: [route("alpha-free", tool_call_ok=True)])
    _, text = open_models(client, csrf)
    assert f'alpha-free<span class="badge ok">{ui.BADGE_TOOL_PROVEN}</span>' in text
