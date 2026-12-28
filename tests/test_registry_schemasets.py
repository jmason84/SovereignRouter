"""Registry schema: capabilities, probe block, modality, top-level model_sets,
backward-compat defaults, and unknown-set/capability rejection.

Leaf 01 contract — must fail RED until implemented."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from registry import ModelEntry, Registry, load_registry  # noqa: E402

SEED = ROOT / "src" / "registry.json"


# ---------------------------------------------------------------------------
# Per-entry schema: capabilities, probe, modality
# ---------------------------------------------------------------------------

def test_every_entry_exposes_capabilities(tmp_path):
    """Leaf 01: each ModelEntry gains a `capabilities` list field."""
    reg = _minimal_registry(tmp_path)
    entry = reg.entries[0]
    # RED: ModelEntry has no 'capabilities' field yet
    assert isinstance(entry.capabilities, list)
    assert "chat" in entry.capabilities


def test_entry_with_supports_tools_gets_tool_calling_capability(tmp_path):
    """Entries with supports_tools=True seed capabilities=["chat","tool_calling"]."""
    reg = _minimal_registry(tmp_path)
    entry = reg.entries[0]
    # RED: ModelEntry has no 'capabilities' field yet
    if entry.supports_tools:
        assert "tool_calling" in entry.capabilities


def test_every_entry_exposes_modality(tmp_path):
    """Leaf 01: each ModelEntry gains a `modality` string field, default 'chat'."""
    reg = _minimal_registry(tmp_path)
    entry = reg.entries[0]
    # RED: ModelEntry has no 'modality' field yet
    assert isinstance(entry.modality, str)
    assert entry.modality == "chat"


def test_entry_probe_block_uses_new_schema(tmp_path):
    """Leaf 01: probe block has the shape {tool_call_ok, json_ok, reasoning_leak,
    ttft_ms, tps, probed_at}. Absent = unprobed."""
    reg = _minimal_registry(tmp_path)
    entry = reg.entries[0]
    # RED: 'probe' exists as old shape; new field assertions fail
    probe = entry.probe or {}
    if probe:  # probed entries
        for key in ("tool_call_ok", "json_ok", "reasoning_leak", "ttft_ms", "tps", "probed_at"):
            assert key in probe, f"missing probe.{key}"
    else:  # unprobed entries — the field exists as None/empty
        assert probe == {} or probe is None


def test_backward_compat_entry_missing_capabilities_gets_default(tmp_path):
    """Entry loaded without 'capabilities' defaults to ['chat']."""
    reg = _load_raw(tmp_path, [{"id": "p/m", "provider": "p", "model": "m",
                                "lane": "paid", "quality": {"chat": 3},
                                "context_tokens": 4096}])
    entry = reg.entries[0]
    # RED: ModelEntry has no 'capabilities' field — AttributeError
    assert entry.capabilities == ["chat"]


def test_backward_compat_entry_missing_modality_gets_default(tmp_path):
    """Entry loaded without 'modality' defaults to 'chat'."""
    reg = _load_raw(tmp_path, [{"id": "p/m2", "provider": "p", "model": "m2",
                                "lane": "paid", "quality": {"chat": 3},
                                "context_tokens": 4096}])
    entry = reg.entries[0]
    # RED: ModelEntry has no 'modality' field — AttributeError
    assert entry.modality == "chat"


def test_backward_compat_entry_missing_probe_is_unprobed(tmp_path):
    """Entry loaded without 'probe' gets probe={} — unprobed entries must
    NOT carry the new-style probe block fields (tool_call_ok etc) unless
    the probe pipeline ran."""
    reg = _load_raw(tmp_path, [{"id": "p/m3", "provider": "p", "model": "m3",
                                "lane": "paid", "quality": {"chat": 3},
                                "context_tokens": 4096}])
    entry = reg.entries[0]
    # RED: probe block validation function does not exist yet — no way
    # to distinguish probed from unprobed entries at the schema level
    from registry import probe_is_unprobed  # type: ignore[import-unused]
    assert probe_is_unprobed(entry.probe)


# ---------------------------------------------------------------------------
# Top-level model_sets block
# ---------------------------------------------------------------------------

def test_get_model_sets_returns_three_builtin_sets(tmp_path):
    """Leaf 01: registry.get_model_sets() returns sovereign/cheap,
    sovereign/strong, sovereign/premium with documented policies."""
    reg = _minimal_registry(tmp_path)
    # RED: Registry has no 'get_model_sets' method
    sets = reg.get_model_sets()
    assert "sovereign/cheap" in sets
    assert "sovereign/strong" in sets
    assert "sovereign/premium" in sets


def test_sovereign_cheap_policy(tmp_path):
    """sovereign/cheap has selection_policy='free_first' and
    capabilities=['chat', 'embeddings']."""
    reg = _minimal_registry(tmp_path)
    # RED: Registry has no 'get_model_sets' method
    cheap = reg.get_model_sets()["sovereign/cheap"]
    assert cheap["selection_policy"] == "free_first"
    assert cheap["capabilities"] == ["chat", "embeddings"]


def test_sovereign_strong_policy(tmp_path):
    """sovereign/strong has selection_policy='quality_first' and
    capabilities=['chat', 'tool_calling']."""
    reg = _minimal_registry(tmp_path)
    # RED: Registry has no 'get_model_sets' method
    strong = reg.get_model_sets()["sovereign/strong"]
    assert strong["selection_policy"] == "quality_first"
    assert strong["capabilities"] == ["chat", "tool_calling"]


def test_sovereign_premium_policy(tmp_path):
    """sovereign/premium has selection_policy='premium_only' and
    capabilities=['chat', 'tool_calling']."""
    reg = _minimal_registry(tmp_path)
    # RED: Registry has no 'get_model_sets' method
    premium = reg.get_model_sets()["sovereign/premium"]
    assert premium["selection_policy"] == "premium_only"
    assert premium["capabilities"] == ["chat", "tool_calling"]


def test_unknown_model_set_name_rejected(tmp_path):
    """An unknown set name in model_sets raises load-time error."""
    raw = json.loads(SEED.read_text())
    raw.setdefault("model_sets", {})["sovereign/bogus"] = {
        "selection_policy": "free_first", "capabilities": ["chat"]}
    p = tmp_path / "bad-sets.json"
    p.write_text(json.dumps(raw))
    # RED: load_registry does not validate model_sets yet — no ValueError raised
    with pytest.raises(ValueError, match="unknown.*set|bogus"):
        load_registry(p)


def test_unknown_capability_value_rejected(tmp_path):
    """An unknown capability value in an entry raises load-time error."""
    raw = json.loads(SEED.read_text())
    raw["models"][0]["capabilities"] = ["chat", "telepathy"]
    p = tmp_path / "bad-cap.json"
    p.write_text(json.dumps(raw))
    # RED: load_registry does not validate capability values yet — no ValueError
    with pytest.raises(ValueError, match="unknown.*capability|telepathy"):
        load_registry(p)


def test_unknown_set_name_in_get_model_sets_raises(tmp_path):
    """Calling get_model_sets() with an unknown name raises KeyError/ValueError."""
    reg = _minimal_registry(tmp_path)
    # RED: Registry has no 'get_model_sets' method at all
    with pytest.raises((KeyError, ValueError)):
        reg.get_model_sets()["sovereign/does-not-exist"]


# ---------------------------------------------------------------------------
# Canonical capability values
# ---------------------------------------------------------------------------

def test_capability_values_are_from_canonical_set(tmp_path):
    """Canonical capabilities: chat, tool_calling, embeddings.
    Reserved but unused: tts, stt, video_gen."""
    canonical = {"chat", "tool_calling", "embeddings"}
    reg = _minimal_registry(tmp_path)
    entry = reg.entries[0]
    # RED: ModelEntry has no 'capabilities' field
    for cap in entry.capabilities:
        assert cap in canonical, f"unknown capability {cap!r}"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_registry(tmp_path):
    """Return a Registry loaded from the seed file (works today)."""
    return load_registry(SEED)


def _load_raw(tmp_path, models_list):
    """Load a minimal registry from a bare model list."""
    p = tmp_path / "inline.json"
    p.write_text(json.dumps({"models": models_list}))
    return load_registry(p)