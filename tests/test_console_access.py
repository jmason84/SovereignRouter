"""Two-step sign-in (TOTP) and the read-only viewer. No network; throwaway passwords."""
import base64
import re
import time

import pytest

from test_console import ORIGIN, PASSWORD, console, post, sign_in  # noqa: F401

VIEWER_PASSWORD = "viewer-test-password-1"


def login(client, **fields):
    return post(client, "/login", {"username": "jordan", "password": PASSWORD, **fields})


def secret_of(ui):
    return ui.db.execute("SELECT secret FROM totp").fetchone()[0]


def current_code(ui, offset=0):
    return ui.totp_at(secret_of(ui), int(time.time()) // 30 + offset)


def turn_on(ui, client, csrf):
    page = post(client, "/settings/two-step/start", {"csrf": csrf, "password": PASSWORD}).text
    shown = re.search(r"<code>([A-Z2-7]+)</code>", page)[1]
    assert shown == secret_of(ui).rstrip("=")
    done = post(client, "/settings/two-step/enable", {"csrf": csrf, "code": current_code(ui)})
    return shown, re.findall(r"<code>([0-9a-f]{5}-[0-9a-f]{5})</code>", done.text)


def test_totp_matches_the_rfc_6238_vector(console):
    ui = console[0]
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert ui.totp_at(secret, 59 // 30) == "287082"
    assert ui.totp_at(secret, 1111111109 // 30) == "081804"


def test_sign_in_without_two_step_is_unchanged(console):
    ui, client, _, _ = console
    assert login(client).status_code == 303
    assert client.get("/settings/two-step").status_code == 200


def test_setup_needs_the_password_and_a_right_code(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    assert post(client, "/settings/two-step/start", {"csrf": csrf, "password": "wrong-password"}).status_code == 401
    post(client, "/settings/two-step/start", {"csrf": csrf, "password": PASSWORD})
    bad = post(client, "/settings/two-step/enable", {"csrf": csrf, "code": "000000"})
    assert bad.status_code == 400 and not ui.totp_enabled()
    assert post(client, "/settings/two-step/enable", {"csrf": "x", "code": current_code(ui)}).status_code == 403


def test_with_two_step_on_a_code_is_required_and_cannot_be_replayed(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    _, recovery = turn_on(ui, client, csrf)
    assert len(recovery) == 8 and ui.totp_enabled()
    client.cookies.clear()
    assert login(client).status_code == 401
    assert login(client, code="123456").status_code == 401
    # the setup code's step is spent; the next step's code is accepted exactly once
    code = current_code(ui, 1)
    assert login(client, code=code).status_code == 303
    client.cookies.clear()
    assert login(client, code=code).status_code == 401
    log = [r[0] for r in ui.db.execute("SELECT detail FROM audit WHERE action='auth.sign_in_failed'")]
    assert any("authentication code" in d for d in log)


def test_recovery_codes_work_once(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    _, recovery = turn_on(ui, client, csrf)
    client.cookies.clear()
    assert login(client, code=recovery[0]).status_code == 303
    client.cookies.clear()
    assert login(client, code=recovery[0]).status_code == 401
    assert login(client, code=recovery[1].replace("-", "")).status_code == 303
    assert "auth.recovery_code_used" in [r[0] for r in ui.db.execute("SELECT action FROM audit")]


def test_turning_it_off_needs_password_and_a_code(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    _, recovery = turn_on(ui, client, csrf)
    assert post(client, "/settings/two-step/disable", {"csrf": csrf, "password": PASSWORD, "code": "111111"}).status_code == 400
    assert ui.totp_enabled()
    off = post(client, "/settings/two-step/disable", {"csrf": csrf, "password": PASSWORD, "code": recovery[0]})
    assert off.status_code == 200 and not ui.totp_enabled()
    assert ui.db.execute("SELECT count(*) FROM recovery").fetchone()[0] == 0


def test_secrets_never_reach_the_audit_log(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    shown, recovery = turn_on(ui, client, csrf)
    text = "\n".join(str(r) for r in ui.db.execute("SELECT * FROM audit"))
    assert shown not in text and not any(c.replace("-", "") in text for c in recovery)


# ---- viewer
def make_viewer(client, csrf):
    return post(client, "/settings/viewer/set", {"csrf": csrf, "password": PASSWORD, "new": VIEWER_PASSWORD})


def test_viewer_can_read_everything_and_change_nothing(console):
    ui, client, keys, _ = console
    csrf = sign_in(client)
    assert make_viewer(client, csrf).status_code == 200
    client.cookies.clear()
    assert post(client, "/login", {"username": "viewer", "password": VIEWER_PASSWORD}).status_code == 303
    for path in ("/", "/clients", "/models", "/changes", "/help", "/settings/keys", "/policy"):
        assert client.get(path).status_code == 200, path
    vcsrf = re.search('name=csrf value="([^"]+)', client.get("/").text)[1]
    for path, fields in (("/settings/keys/save", {"provider": "groq", "key": "viewer-attempt-key-1"}),
                         ("/settings/password", {"password": VIEWER_PASSWORD, "new": "x" * 14, "again": "x" * 14}),
                         ("/settings/viewer/remove", {"password": PASSWORD}),
                         ("/settings/two-step/start", {"password": PASSWORD}),
                         ("/clients/create", {"id": "evil"}), ("/providers/remove", {"provider": "groq", "confirm": "groq"})):
        reply = post(client, path, {"csrf": vcsrf, **fields})
        assert reply.status_code == 403, path
    assert not list(keys.iterdir())
    assert post(client, "/logout", {"csrf": vcsrf}).status_code == 303
    rows = ui.db.execute("SELECT actor,action,ok FROM audit WHERE action LIKE 'auth.viewer%' OR actor='viewer'").fetchall()
    assert ("viewer", "auth.sign_in", 1) in rows and sum(1 for r in rows if r[1] == "auth.viewer_blocked") >= 6


def test_viewer_is_not_asked_for_a_code_and_owner_still_is(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    make_viewer(client, csrf)
    turn_on(ui, client, csrf)
    client.cookies.clear()
    assert post(client, "/login", {"username": "viewer", "password": VIEWER_PASSWORD}).status_code == 303
    client.cookies.clear()
    assert login(client).status_code == 401


def test_viewer_wrong_password_and_no_viewer_account(console):
    ui, client, _, _ = console
    assert post(client, "/login", {"username": "viewer", "password": VIEWER_PASSWORD}).status_code == 401
    csrf = sign_in(client)
    make_viewer(client, csrf)
    client.cookies.clear()
    assert post(client, "/login", {"username": "viewer", "password": PASSWORD}).status_code == 401
    assert post(client, "/login", {"username": "viewer", "password": "wrong-password-xx"}).status_code == 401


def test_changing_or_removing_the_viewer_ends_their_sessions(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    make_viewer(client, csrf)
    assert ui.db.execute("SELECT count(*) FROM sessions WHERE role='viewer'").fetchone()[0] == 0
    client.cookies.clear()
    post(client, "/login", {"username": "viewer", "password": VIEWER_PASSWORD})
    assert ui.db.execute("SELECT count(*) FROM sessions WHERE role='viewer'").fetchone()[0] == 1
    client.cookies.clear()
    csrf = sign_in(client)
    assert post(client, "/settings/viewer/remove", {"csrf": csrf, "password": PASSWORD}).status_code == 200
    assert ui.db.execute("SELECT count(*) FROM sessions WHERE role='viewer'").fetchone()[0] == 0
    assert ui.db.execute("SELECT count(*) FROM viewer").fetchone()[0] == 0


def test_short_viewer_password_is_refused(console):
    ui, client, _, _ = console
    csrf = sign_in(client)
    assert post(client, "/settings/viewer/set", {"csrf": csrf, "password": PASSWORD, "new": "short"}).status_code == 400
    assert ui.db.execute("SELECT count(*) FROM viewer").fetchone()[0] == 0
