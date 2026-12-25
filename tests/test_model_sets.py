"""Model-set resolution: sovereign/cheap|strong|premium, intra-set failover,
sensitivity wall, premium gate, rule-12 binding, shadow parity.

Leaf 02 contract — must fail RED until implemented."""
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
# Set resolution: sovereign/* model strings resolve to ordered candidate lists
# ---------------------------------------------------------------------------

def test_resolve_set_function_exists():
    """Leaf 02 exposes resolve_model_set(set_name, capability, ...)."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_sovereign_cheap_returns_ordered_candidates():
    """resolve_model_set('sovereign/cheap') returns an ordered list of
    candidate model strings filtered by capability + policy."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_sovereign_strong_returns_ordered_candidates():
    """resolve_model_set('sovereign/strong') returns quality-first ordered
    candidates."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_sovereign_premium_returns_ordered_candidates():
    """resolve_model_set('sovereign/premium') returns premium-only
    candidates."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_capability_header_filters_within_set():
    """X-Sovereign-Capability header filters candidates within the set
    to only those with the matching capability."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_unknown_sovereign_set_raises():
    """An unknown sovereign/* set name raises KeyError/ValueError."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


# ---------------------------------------------------------------------------
# Intra-set failover
# ---------------------------------------------------------------------------

def test_intra_set_failover_function_exists():
    """Leaf 02 exposes a function that advances within a set on failure."""
    from gateway import set_failover  # type: ignore[import-unused]
    # RED: set_failover does not exist — ImportError


def test_intra_set_failover_records_set_failover_marker():
    """On upstream_hang/upstream_slow/429, set failover records
    set_failover:<from>-><to>."""
    from gateway import set_failover  # type: ignore[import-unused]
    # RED: set_failover does not exist — ImportError


def test_intra_set_failover_stays_within_set():
    """Intra-set failover advances within the set before any cross-set
    escalation."""
    from gateway import set_failover  # type: ignore[import-unused]
    # RED: set_failover does not exist — ImportError


# ---------------------------------------------------------------------------
# Sensitivity wall + premium gate + rule-12 bind inside set resolution
# ---------------------------------------------------------------------------

def test_sensitivity_wall_binds_inside_set_resolution():
    """Sensitivity wall applies within set resolution — a set never
    relaxes policy for sensitive requests."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_premium_gate_binds_inside_set_resolution():
    """Premium gate applies within set resolution — a client without
    premium_allowed cannot resolve sovereign/premium."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


def test_rule_12_never_dead_end_binds_inside_set():
    """Rule-12 (never-dead-end cascade) binds inside set resolution."""
    from gateway import resolve_model_set  # type: ignore[import-unused]
    # RED: resolve_model_set does not exist — ImportError


# ---------------------------------------------------------------------------
# Shadow parity: /v1/shadow mirrors set resolution exactly
# ---------------------------------------------------------------------------

def test_shadow_uses_set_resolution():
    """/v1/shadow uses the same resolve_model_set function for
    sovereign/* model strings."""
    from gateway import shadow_resolve  # type: ignore[import-unused]
    # RED: shadow_resolve does not exist — ImportError


def test_shadow_resolve_with_capability():
    """/v1/shadow's set resolution respects X-Sovereign-Capability."""
    from gateway import shadow_resolve  # type: ignore[import-unused]
    # RED: shadow_resolve does not exist — ImportError


def test_shadow_records_intra_set_failover():
    """/v1/shadow mirrors intra-set failover with set_failover markers."""
    from gateway import shadow_resolve  # type: ignore[import-unused]
    # RED: shadow_resolve does not exist — ImportError


# ---------------------------------------------------------------------------
# Existing aliases map onto built-in sets (unit level)
# ---------------------------------------------------------------------------

def test_alias_mapping_function_exists():
    """Leaf 02 exposes an alias-to-set mapping."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError


def test_cheap_alias_maps_to_sovereign_cheap():
    """The 'cheap' alias maps to sovereign/cheap."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["cheap"] == "sovereign/cheap"


def test_strong_alias_maps_to_sovereign_strong():
    """The 'strong' alias maps to sovereign/strong."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["strong"] == "sovereign/strong"


def test_premium_alias_maps_to_sovereign_premium():
    """The 'premium' alias maps to sovereign/premium."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["premium"] == "sovereign/premium"


def test_auto_alias_maps_to_sovereign_strong():
    """The 'auto' alias maps to sovereign/strong."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["auto"] == "sovereign/strong"


def test_code_alias_maps_to_sovereign_strong():
    """The 'code' alias maps to sovereign/strong."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["code"] == "sovereign/strong"


def test_long_alias_maps_to_sovereign_cheap():
    """The 'long' alias maps to sovereign/cheap."""
    from gateway import ALIAS_TO_SET  # type: ignore[import-unused]
    # RED: ALIAS_TO_SET does not exist — ImportError
    assert ALIAS_TO_SET["long"] == "sovereign/cheap"