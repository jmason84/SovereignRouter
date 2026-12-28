"""Console onboarding wizard — Leaf 04 extensions: probe queue status endpoint,
auto-add endpoint, capability badges, secrets/ key handling, catalog diff.

Leaf 04 contract — must fail RED until implemented.

The v0.15.1 wizard already has POST /providers/wizard/probe and
GET /providers/wizard/models. Leaf 04 adds new endpoints and functions."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("console/src", "tools", "src"):
    sys.path.insert(0, str(ROOT / folder))

import keeper  # noqa: E402,F401

from test_console import ORIGIN, console, post, sign_in  # noqa: E402,F401
from test_keeper import files, models, offline_tokens  # noqa: E402,F401

KEY = "wz-test-key-abcdef"


# ---------------------------------------------------------------------------
# NEW endpoint: GET /providers/wizard/probe-status
# ---------------------------------------------------------------------------

def test_probe_status_endpoint_exists(console):
    """Leaf 04: GET /providers/wizard/probe-status shows probe queue
    progress. Does not exist in v0.15.1."""
    ui, client, keys, data = console
    # RED: endpoint not registered — Leaf 04 must add it
    assert "/providers/wizard/probe-status" in {r.path for r in ui.app.routes}


def test_probe_status_returns_queue_info(console):
    """GET /providers/wizard/probe-status returns probe queue state."""
    ui, client, keys, data = console
    r = client.get("/providers/wizard/probe-status")
    # RED: endpoint doesn't exist — 404
    assert r.status_code == 200
    payload = r.json()
    assert any(k in payload for k in ("queue", "progress", "status",
                                       "pending", "completed", "total"))


# ---------------------------------------------------------------------------
# NEW endpoint: POST /providers/wizard/add
# ---------------------------------------------------------------------------

def test_wizard_add_endpoint_exists(console):
    """Leaf 04: POST /providers/wizard/add auto-adds passing models.
    Does not exist in v0.15.1."""
    ui, client, keys, data = console
    # RED: endpoint not registered — Leaf 04 must add it
    assert "/providers/wizard/add" in {r.path for r in ui.app.routes}


def test_wizard_add_auto_adds_passing_models(console):
    """POST /providers/wizard/add auto-adds passing models to registry."""
    ui, client, keys, data = console
    csrf = sign_in(client)
    r = post(client, "/providers/wizard/add",
             {"csrf": csrf, "token": "dummy-token",
              "models": json.dumps(["alpha-free"])})
    # RED: endpoint doesn't exist — 404
    assert r.status_code in (200, 303)
    if r.status_code == 200:
        payload = r.json()
        assert payload.get("ok") or payload.get("added") is not None


# ---------------------------------------------------------------------------
# NEW: SECRETS_DIR constant on router_ui
# ---------------------------------------------------------------------------

def test_secrets_dir_configured(console):
    """Leaf 04: router_ui.SECRETS_DIR points to the secrets directory.
    Does not exist in v0.15.1."""
    ui, client, keys, data = console
    # RED: SECRETS_DIR not configured — Leaf 04 must add it
    assert hasattr(ui, "SECRETS_DIR"), "SECRETS_DIR not defined"


def test_wizard_writes_key_mode_600_to_secrets(console, monkeypatch, tmp_path):
    """API keys from the wizard are written mode-600 under secrets/."""
    ui, client, keys, data = console
    csrf = sign_in(client)
    secrets = tmp_path / "secrets"
    secrets.mkdir(exist_ok=True)
    # RED: SECRETS_DIR doesn't exist on ui — AttributeError
    monkeypatch.setattr(ui, "SECRETS_DIR", str(secrets))
    r = post(client, "/providers/wizard/probe",
             {"csrf": csrf, "provider": "__custom__", "name": "secretllm",
              "base_url": "https://api.secretllm.example/v1", "key": KEY})
    if r.status_code in (200, 303):
        key_files = list(secrets.glob("*.key")) if secrets.exists() else []
        assert len(key_files) > 0, "no key file written to secrets/"
        mode = stat.S_IMODE(key_files[0].stat().st_mode)
        assert mode == 0o600, f"key file mode {mode:o} != 600"


# ---------------------------------------------------------------------------
# NEW: Capability badge constants
# ---------------------------------------------------------------------------

def test_badge_tool_proven_defined(console):
    """Leaf 04: BADGE_TOOL_PROVEN or BADGES dict with Tool-Proven entry.
    Does not exist in v0.15.1."""
    ui, client, keys, data = console
    badges = getattr(ui, "BADGE_TOOL_PROVEN", None) or getattr(ui, "BADGES", None)
    # RED: no badge constants defined
    assert badges is not None
    if isinstance(badges, dict):
        assert "Tool-Proven" in badges.values() or "Tool-Proven" in badges


def test_badge_slow_dribbler_defined(console):
    """Leaf 04: Slow Dribbler badge constant. Does not exist in v0.15.1."""
    ui, client, keys, data = console
    badges = getattr(ui, "BADGE_SLOW_DRIBBLER", None) or getattr(ui, "BADGES", None)
    assert badges is not None
    if isinstance(badges, dict):
        assert "Slow Dribbler" in badges.values() or "Slow Dribbler" in badges


def test_badge_reasoning_leak_defined(console):
    """Leaf 04: Reasoning Leak badge constant. Does not exist in v0.15.1."""
    ui, client, keys, data = console
    badges = getattr(ui, "BADGE_REASONING_LEAK", None) or getattr(ui, "BADGES", None)
    assert badges is not None
    if isinstance(badges, dict):
        assert "Reasoning Leak" in badges.values() or "Reasoning Leak" in badges


# ---------------------------------------------------------------------------
# NEW: Catalog diff function (shows only NEW models)
# ---------------------------------------------------------------------------

def test_catalog_diff_function_defined(console):
    """Leaf 04: catalog_diff function exists on router_ui.
    Does not exist in v0.15.1."""
    ui, client, keys, data = console
    diff_fn = getattr(ui, "catalog_diff", None) or getattr(ui, "wizard_catalog_diff", None)
    # RED: no catalog diff function
    assert diff_fn is not None


# ---------------------------------------------------------------------------
# Key never leaks (existing behaviour, but Leaf 04 must preserve it)
# ---------------------------------------------------------------------------

def test_key_never_in_response(console):
    """API keys never appear in API responses or redirect URLs."""
    ui, client, keys, data = console
    csrf = sign_in(client)
    r = post(client, "/providers/wizard/probe",
             {"csrf": csrf, "provider": "__custom__", "name": "hiddentest",
              "base_url": "https://api.hiddentest.example/v1", "key": KEY})
    if r.status_code in (200, 303, 400, 502):
        assert KEY not in r.text, "API key leaked in response body"
        if r.status_code == 303:
            assert KEY not in r.headers.get("location", "")


def test_key_never_in_env(console):
    """No *_API_KEY env is set by the wizard for the new key."""
    ui, client, keys, data = console
    # RED: wizard_add function doesn't exist yet
    assert hasattr(ui, "wizard_add") or hasattr(ui, "WIZARD_ENV_SAFE")
    for k, v in __import__("os").environ.items():
        if k.endswith("_API_KEY"):
            assert KEY not in v