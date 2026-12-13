"""The user-facing catalog and offline importer agree about excluded listings."""
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://router.launchcollective.org"
PASSWORD = "catalog-test-password"


def cards():
    text = {"input_modalities": ["text"], "output_modalities": ["text"]}
    result = {
        slug: {
            "id": slug, "architecture": dict(text), "context_length": 8192,
            "pricing": {"prompt": "0.000001", "completion": "0.000002"},
        }
        for slug in ("vendor/report:batch", "vendor/media", "vendor/auto",
                     "vendor/collision", "vendor/ready", "vendor/registered")
    }
    result["vendor/media"]["architecture"]["output_modalities"] = ["text", "image"]
    result["vendor/auto"]["pricing"]["prompt"] = "-1"
    return result


def registry():
    return {"models": [
        {"id": "deepinfra/existing", "provider": "deepinfra", "model": "vendor/collision",
         "lane": "paid", "quality": {"chat": 3}, "context_tokens": 8192},
        {"id": "openrouter/existing", "provider": "openrouter", "model": "vendor/registered",
         "lane": "paid", "quality": {"chat": 3}, "context_tokens": 8192, "enabled": False},
    ]}


def test_console_explains_each_exclusion_without_hiding_listings(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "console/src"))
    monkeypatch.setenv("UI_DATA", str(tmp_path))
    (tmp_path / "initial-password").write_text(PASSWORD)
    sys.modules.pop("router_ui", None)
    import router_ui

    monkeypatch.setattr(router_ui, "inventory", lambda _: registry()["models"])
    monkeypatch.setattr(router_ui, "fetch_openrouter_catalog", cards)
    client = TestClient(router_ui.app, base_url=ORIGIN)
    assert client.get("/catalog?provider=openrouter", follow_redirects=False).status_code == 303
    assert client.post("/login", headers={"Origin": ORIGIN}, follow_redirects=False,
                       data={"username": "jordan", "password": PASSWORD}).status_code == 303
    expected = {
        "vendor/report:batch": "Requires Batch API",
        "vendor/media": "Requires output-modality support",
        "vendor/auto": "No fixed token price",
        "vendor/collision": "Would change an existing model lookup",
        "vendor/ready": "Eligible for disabled import",
        "vendor/registered": "Disabled",
    }
    for slug, explanation in expected.items():
        response = client.get("/catalog", params={"provider": "openrouter", "q": slug})
        assert response.status_code == 200 and "Showing 1" in response.text
        assert explanation in response.text, slug
    assert "6 public listings" in client.get("/catalog?provider=openrouter").text


def test_import_skips_the_four_unsupported_types_and_preserves_lookup(tmp_path):
    snapshot, source = tmp_path / "catalog.json", tmp_path / "registry.json"
    snapshot.write_text(json.dumps({"data": list(cards().values())}))
    source.write_text(json.dumps(registry()))
    result = subprocess.run([
        sys.executable, str(ROOT / "tools/router_research/import_openrouter_catalog.py"),
        str(source), "--catalog", str(snapshot), "--date", "2026-12-13",
    ], check=True, capture_output=True, text=True)
    assert json.loads(result.stderr)["counts"] == {
        "added_disabled": 1, "already_registered": 1, "batch_api": 1,
        "dynamic_pricing": 1, "existing_model_resolution": 1, "mixed_or_non_text_output": 1,
    }
    rows = json.loads(result.stdout)["models"]
    assert rows[:2] == registry()["models"]
    assert rows[2]["id"] == "openrouter/vendor/ready" and rows[2]["enabled"] is False
