"""Console audit log (Changes page) and dashboard history / error state.

No live system is touched: the metrics exporter is a throwaway local HTTP server
or a stub, the key and client writers run on temp sockets, the gateway is stubbed."""
import http.server
import json
import re
import socket
import sqlite3
import threading
import time
import urllib.error

import pytest

from test_client_console import ADMIN, create, shown_key, stack  # noqa: F401 (fixture)
from test_console import PASSWORD, console, sign_in  # noqa: F401 (fixture)

ORIGIN = "https://router.launchcollective.org"


def post(client, path, fields):
    return client.post(path, data=fields, headers={"origin": ORIGIN}, follow_redirects=False)


class Exporter:
    """A local stand-in for the metrics exporter whose answer the test controls."""

    def __init__(self):
        self.status, self.body = 200, ""
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = outer.body.encode()
                self.send_response(outer.status)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/metrics"

    def serve(self, requests=120, tokens=45000, up=1):
        self.status = 200
        self.body = (f'sovereign_requests_today{{client="a"}} {requests - 20}\n'
                     f'sovereign_requests_today{{client="b"}} 20\n'
                     f"sovereign_tokens_today {tokens}\nsovereign_exporter_up {up}\n")


@pytest.fixture(autouse=True)
def exporter(monkeypatch):
    server = Exporter()
    monkeypatch.setenv("METRICS_URL", server.url)
    monkeypatch.setenv("METRICS_SAMPLE_SECONDS", "0")
    yield server
    server.server.shutdown()
    server.server.server_close()


def raw_db(data):
    return "\n".join(str(r) for t in ("audit", "metric_samples", "sessions", "account")
                     for r in sqlite3.connect(data / "auth.sqlite").execute(f"SELECT * FROM {t}"))


def audit_rows(ui):
    return ui.db.execute("SELECT actor,action,target,detail,ok FROM audit ORDER BY id").fetchall()


# ------------------------------------------------------------------ audit log
def test_changes_page_is_a_real_log_with_an_empty_state(console):
    ui, client, _, _ = console
    assert client.get("/changes", follow_redirects=False).status_code == 303
    sign_in(client)
    text = client.get("/changes").text
    assert "not built yet" not in text and "Planned." not in text
    assert "Audit log" in text and "auth.sign_in" in text  # the sign-in above is the first entry
    ui.db.execute("DELETE FROM audit")
    assert "No changes recorded yet" in client.get("/changes").text


def test_sign_ins_are_logged_and_a_failed_one_keeps_no_typed_text(console):
    ui, client, _, data = console
    post(client, "/login", {"username": "mallory-typed-name", "password": "wrong-typed-password"})
    sign_in(client)
    rows = audit_rows(ui)
    assert ("unknown", "auth.sign_in_failed", "", "Wrong username or password", 0) in rows
    assert ("jordan", "auth.sign_in", "", "", 1) in rows
    dump = raw_db(data)
    assert "mallory-typed-name" not in dump and "wrong-typed-password" not in dump
    assert "Failed" in client.get("/changes?kind=security").text


def test_key_changes_log_provider_and_fingerprint_never_the_key(console):
    ui, client, keys, data = console
    csrf = sign_in(client)
    secret = "sk-test-very-secret-key-0123456789"
    post(client, "/settings/keys/save", {"csrf": csrf, "provider": "groq", "key": secret})
    post(client, "/settings/keys/save", {"csrf": csrf, "provider": "nope", "key": secret})
    post(client, "/settings/keys/save", {"csrf": csrf, "provider": "groq", "key": secret + "2"})
    post(client, "/settings/keys/undo", {"csrf": csrf, "provider": "groq"})
    keyrows = [r for r in audit_rows(ui) if r[1].startswith("key.")]
    assert [(r[1], r[2], r[4]) for r in keyrows] == [
        ("key.save", "groq", 1), ("key.save", "nope", 0), ("key.save", "groq", 1), ("key.undo", "groq", 1)]
    assert "Fingerprint" in keyrows[0][3] and "Unknown provider" in keyrows[1][3]
    page = client.get("/changes?kind=keys").text
    assert "groq" in page and "key.undo" in page
    assert "key.save" in page
    for text in (page, raw_db(data)):
        assert secret not in text and "very-secret" not in text


def test_password_change_is_logged_without_either_password(console):
    ui, client, _, data = console
    csrf = sign_in(client)
    new = "brand-new-password-987"
    assert post(client, "/settings/password", {"csrf": csrf, "password": PASSWORD, "new": new, "again": new}).status_code == 200
    assert ("jordan", "auth.password_change", "console") == audit_rows(ui)[-1][:3]
    dump = raw_db(data) + client.get("/changes").text
    assert new not in dump and PASSWORD not in dump


def test_client_actions_are_logged_and_keys_never_stored(stack):
    client, csrf, clients_file, calls, tmp = stack
    import router_ui as ui
    key = shown_key(create(client, csrf, **{"admin_key": ADMIN}))
    rotated = shown_key(post(client, "/clients/pilot/rotate", {"csrf": csrf, "overlap_minutes": "30", "admin_key": ADMIN}))
    post(client, "/clients/pilot/disable", {"csrf": csrf})
    post(client, "/clients/pilot/enable", {"csrf": csrf, "admin_key": ADMIN})
    post(client, "/clients/pilot/delete", {"csrf": csrf, "confirm": "wrong"})
    post(client, "/clients/pilot/delete", {"csrf": csrf, "confirm": "pilot"})
    post(client, "/clients/create", {"csrf": csrf, "id": "Bad Id", "lane_paid": "1", "daily_target_usd": "1"})
    rows = [r for r in audit_rows(ui) if r[1].startswith("client.")]
    assert [(r[1], r[2], r[4]) for r in rows] == [
        ("client.create", "pilot", 1), ("client.rotate", "pilot", 1), ("client.disable", "pilot", 1),
        ("client.enable", "pilot", 1), ("client.delete", "pilot", 0), ("client.delete", "pilot", 1),
        ("client.create", "Bad Id", 0)]
    assert "private-free, paid" in rows[0][3] and "daily target USD 2.5" in rows[0][3]
    assert "Router reloaded" in rows[0][3] and "Old key kept for 30 min" in rows[1][3]
    assert "Not yet applied" in rows[2][3]  # no admin key given
    assert "Type the client id" in rows[4][3]
    text = client.get("/changes?kind=clients").text + "\n".join(str(r) for r in ui.db.execute("SELECT * FROM audit"))
    for secret in (key, rotated, ADMIN):
        assert secret not in text
    assert "client.rotate" in text


def test_policy_and_approvals_are_logged(console, monkeypatch):
    ui, client, _, data = console
    monkeypatch.setenv("OPERATOR_POLICY_DB", str(data / "policy.sqlite"))
    monkeypatch.setattr(ui, "inventory", lambda name: [{"id": "hermes" if name == "clients" else "demo"}])
    (data / "queue.json").write_text(json.dumps([{"key": "openrouter|v/m", "provider": "openrouter", "model": "v/m",
                                                  "input": 1.0, "output": 2.0, "context": 8000, "test_usd": 0.1}]))
    csrf = sign_in(client)
    assert "No revisions yet" in client.get("/changes").text
    fields = dict(csrf=csrf, action="warning", base="0", client="hermes", amount="2.50")
    assert post(client, "/policy/apply", fields).status_code == 303
    assert post(client, "/policy/apply", dict(csrf=csrf, action="rollback", base=1, restore=0)).status_code == 303
    assert post(client, "/approvals", {"csrf": csrf, "m0": "openrouter|v/m"}).status_code == 200
    rows = {r[1]: r for r in audit_rows(ui)}
    assert rows["policy.warning"][2] == "revision 1" and "USD 2.50" in rows["policy.warning"][3]
    assert rows["policy.rollback"][2] == "revision 2"
    assert rows["models.approve"][3] == "openrouter|v/m"
    page = client.get("/changes?kind=rules").text
    assert "policy.warning" in page and "policy.rollback" in page and "models.approve" not in page
    assert "Revision 2" in page and "Revision 1" in page  # revision list from the policy store


def test_filter_and_paging(console):
    ui, client, _, _ = console
    sign_in(client)
    for i in range(120):
        ui.auditlog.record(ui.db, "client.rotate", f"c{i:03d}", "x")
    ui.auditlog.record(ui.db, "key.save", "groq", "y")
    first = client.get("/changes").text
    assert "Page 1 of 3" in first and "c119" in first and "c060" not in first
    assert "c060" in client.get("/changes?p=2").text
    only_keys = client.get("/changes?kind=keys").text
    assert "groq" in only_keys and "c119" not in only_keys
    assert "Page 1 of 1" not in only_keys  # single page: no pager
    assert client.get("/changes?kind=bogus&p=99").status_code == 200  # bad input falls back


def test_hostile_text_is_escaped_and_secrets_are_removed(console):
    ui, client, _, data = console
    sign_in(client)
    ui.auditlog.record(ui.db, "client.create", "<script>alert(1)</script>",
                       "Bearer abc.def.ghi sr-" + "A" * 43 + " " + "f" * 64)
    page = client.get("/changes").text
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page
    dump = raw_db(data)
    assert "Bearer abc" not in dump and "sr-AAAA" not in dump and "f" * 24 not in dump
    assert "[removed]" in page


def test_record_never_raises_when_the_store_fails(console):
    ui, _, _, _ = console
    broken = sqlite3.connect(":memory:")
    assert ui.auditlog.record(broken, "x.y") is False  # no audit table


def test_audit_log_is_capped(console, monkeypatch):
    ui, _, _, _ = console
    monkeypatch.setattr(ui.auditlog, "KEEP_AUDIT_ROWS", 10)
    for i in range(30):
        ui.auditlog.record(ui.db, "client.rotate", str(i))
    assert ui.db.execute("SELECT count(*) FROM audit").fetchone()[0] <= 11


# ------------------------------------------------------------------ dashboard
def test_dashboard_shows_live_values_and_builds_history(console, exporter):
    ui, client, _, _ = console
    exporter.serve(requests=120, tokens=45000)
    sign_in(client)
    text = client.get("/").text
    assert "120" in text and "45,000" in text and "Online" in text and "Metrics are unavailable" not in text
    assert "<h2>History</h2>" in text and "Recent readings" in text and "Reading taken" in text
    assert "<svg" in text and "Requests per day" in text
    day = time.strftime("%Y-%m-%d")
    exporter.serve(requests=300, tokens=90000)
    ui.sample_metrics(force=True)
    assert f"<td>{day}</td><td>300</td><td>90,000</td>" in client.get("/").text.replace("\n", "")


def test_exporter_down_shows_clear_error_and_last_good_values(console, exporter):
    ui, client, _, _ = console
    exporter.serve(requests=777, tokens=5555)
    sign_in(client)
    client.get("/")
    exporter.status, exporter.body = 503, "down"
    ui.sample_metrics(force=True)
    text = client.get("/").text
    assert "temporarily unavailable" not in text
    assert "Metrics are unavailable" in text and "HTTP 503" in text
    assert "last good reading" in text and "777" in text and "5,555" in text
    assert "Routing is not affected" in text and "Not responding" in text
    assert "Failed" in text and "HTTP 503" in text  # the outage is visible in recent readings
    assert "127.0.0.1" not in text  # the address is not echoed


def test_exporter_never_worked_says_so_without_inventing_numbers(console, exporter):
    ui, client, _, _ = console
    exporter.status, exporter.body = 500, ""
    sign_in(client)
    text = client.get("/").text
    assert "No reading has ever succeeded" in text and "Metrics are unavailable" in text
    assert "<dd>—</dd>" in text and "Not responding" in text
    assert "Operator tools" in text  # the rest of the page still renders


@pytest.mark.parametrize("body,status,expected", [
    ("", 404, "HTTP 404"),
    ("garbage line\nsome_other_metric 1\n", 200, "no request or token counters"),
    ("sovereign_requests_today notanumber\n", 200, "numbers the console could not read"),
    ("sovereign_requests_today 5\nsovereign_exporter_up 0\n", 200, "reports that it is offline"),
])
def test_each_failure_has_its_own_plain_reason(console, exporter, body, status, expected):
    ui, _, _, _ = console
    exporter.status, exporter.body = status, body
    result = ui.read_metrics()
    assert result["ok"] is False and expected in result["error"]


def test_refused_and_timed_out_connections(console, monkeypatch):
    ui, _, _, _ = console
    monkeypatch.setenv("METRICS_URL", "http://127.0.0.1:9/metrics")  # nothing listens on the discard port
    assert "could not connect" in ui.read_metrics()["error"]

    def slow(*args, **kwargs):
        raise urllib.error.URLError(socket.timeout("timed out"))

    monkeypatch.setattr(ui.urllib.request, "urlopen", slow)
    assert "did not answer within 5 seconds" in ui.read_metrics()["error"]
    monkeypatch.setattr(ui.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    assert "did not answer within 5 seconds" in ui.read_metrics()["error"]


def test_readings_are_throttled_but_recorded_by_the_background_job(console, exporter):
    ui, client, _, _ = console
    exporter.serve()
    sign_in(client)
    client.get("/")
    client.get("/")
    count = lambda: ui.db.execute("SELECT count(*) FROM metric_samples").fetchone()[0]  # noqa: E731
    assert count() == 1  # a second page load inside a minute reuses the reading
    assert ui.sample_metrics() is None
    ui.sample_metrics(force=True)
    assert count() == 2


def test_daily_summary_and_retention(console):
    ui, _, _, _ = console
    now = 1_800_000_000
    a = ui.auditlog
    for offset, ok, requests in ((0, 1, 10), (60, 1, 40), (120, 0, None), (200000, 1, 7)):
        a.add_sample(ui.db, {"ok": bool(ok), "requests": requests, "tokens": requests and requests * 10,
                             "up": 1, "error": "x"}, now=now - 50 * 86400 + offset)  # old: pruned by the next write
    a.add_sample(ui.db, {"ok": True, "requests": 5, "tokens": 50, "up": 1}, now=now)
    a.add_sample(ui.db, {"ok": True, "requests": 9, "tokens": 90, "up": 1}, now=now + 10)
    a.add_sample(ui.db, {"ok": False, "error": "HTTP 500 sr-" + "B" * 40}, now=now + 20)
    days = a.daily(ui.db, now=now + 30)
    assert len(days) == 1 and days[0]["requests"] == 9 and days[0]["tokens"] == 90
    assert days[0]["checks"] == 3 and days[0]["failed"] == 1
    assert ui.db.execute("SELECT count(*) FROM metric_samples WHERE at<?", (now - 40 * 86400,)).fetchone()[0] == 0
    assert "sr-BBBB" not in a.last_sample(ui.db, ok=False)[5]


def test_ago_wording(console):
    ui, _, _, _ = console
    assert [ui.auditlog.ago(s) for s in (5, 600, 7200, 400000)] == ["5 s ago", "10 min ago", "2 h ago", "4 days ago"]


def test_background_sampler_keeps_readings_while_nobody_is_looking(monkeypatch, tmp_path, exporter):
    import asyncio
    import sys
    data = tmp_path / "d"
    data.mkdir()
    (data / "initial-password").write_text(PASSWORD)
    monkeypatch.setenv("UI_DATA", str(data))
    monkeypatch.setenv("METRICS_SAMPLE_SECONDS", "1")
    sys.modules.pop("router_ui", None)
    import router_ui as ui
    exporter.serve(requests=42)
    from fastapi.testclient import TestClient
    with TestClient(ui.app, base_url=ORIGIN):
        deadline = time.time() + 6
        while time.time() < deadline and not ui.db.execute("SELECT count(*) FROM metric_samples").fetchone()[0]:
            time.sleep(0.2)
    assert ui.auditlog.last_sample(ui.db, ok=True)[2] == 42
    sys.modules.pop("router_ui", None)
