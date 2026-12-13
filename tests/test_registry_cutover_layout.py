"""Support for the live registry layout on VM103: the registry is one file in its own directory
(`/registry/registry.json`), mounted read-only into the gateway and console and read-write into the
keeper, which replaces it atomically so readers never see a half-written file."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src", "console/src", "tools"):
    sys.path.insert(0, str(ROOT / folder))
import keeper  # noqa: E402
from gateway import GatewayConfig, _file_stamp  # noqa: E402
from test_keeper import files, models  # noqa: E402,F401


def test_gateway_reads_the_registry_named_by_the_environment(monkeypatch, tmp_path):
    target = tmp_path / "store" / "registry.json"
    monkeypatch.setenv("SOVEREIGN_REGISTRY_PATH", str(target))
    assert GatewayConfig(state_dir=tmp_path).resolved_registry_path() == target
    explicit = tmp_path / "other.json"
    assert GatewayConfig(state_dir=tmp_path, registry_path=explicit).resolved_registry_path() == explicit


def test_gateway_default_is_unchanged_without_the_variable(monkeypatch, tmp_path):
    monkeypatch.delenv("SOVEREIGN_REGISTRY_PATH", raising=False)
    path = GatewayConfig(state_dir=tmp_path).resolved_registry_path()
    assert path.name == "registry.json" and path.parent == ROOT / "src"


def test_a_replaced_registry_file_is_noticed_even_with_the_same_size_and_time(tmp_path):
    target = tmp_path / "registry.json"
    target.write_text("aaaa")
    before = _file_stamp(target)
    os.utime(target, ns=(1, 1))
    stamp = _file_stamp(target)
    replacement = tmp_path / "new"
    replacement.write_text("bbbb")
    os.utime(replacement, ns=(1, 1))
    os.replace(replacement, target)
    assert _file_stamp(target) != stamp and before != stamp
    assert _file_stamp(tmp_path / "missing") is None


def test_keeper_atomic_publish_keeps_mode_and_leaves_no_temp_files(files, monkeypatch):
    monkeypatch.setattr(keeper, "ATOMIC_REGISTRY", True)
    keeper.REGISTRY.chmod(0o644)
    before = keeper.REGISTRY.stat().st_ino
    keeper.update_registry(lambda models_: models_[0].update(enabled=False))
    assert models(files)["openrouter/old"]["enabled"] is False
    assert keeper.REGISTRY.stat().st_ino != before  # replaced, not rewritten in place
    assert stat.S_IMODE(keeper.REGISTRY.stat().st_mode) == 0o644
    assert not list(keeper.REGISTRY.parent.glob(".registry-*"))
    assert list((files / "keeper" / "backups").glob("registry-*.json"))


def test_keeper_default_still_rewrites_in_place(files, monkeypatch):
    monkeypatch.setattr(keeper, "ATOMIC_REGISTRY", False)
    before = keeper.REGISTRY.stat().st_ino
    keeper.update_registry(lambda models_: models_[0].update(enabled=False))
    assert keeper.REGISTRY.stat().st_ino == before


def test_console_reads_the_registry_from_ui_registry_dir(monkeypatch, tmp_path):
    from test_console import console  # noqa: F401  (fixture module import keeps paths consistent)
    store = tmp_path / "reg"
    store.mkdir()
    (store / "registry.json").write_text(json.dumps({"models": [{"id": "x/y", "provider": "x"}]}))
    monkeypatch.setenv("UI_DATA", str(tmp_path))
    (tmp_path / "initial-password").write_text("pw-for-import-only-123")
    monkeypatch.setenv("UI_REGISTRY_DIR", str(store))
    sys.modules.pop("router_ui", None)
    monkeypatch.syspath_prepend(str(ROOT / "console/src"))
    import router_ui
    assert router_ui.inventory("registry") == [{"id": "x/y", "provider": "x"}]
