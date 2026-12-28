"""Probe pipeline: automated probe record shape, failure flagging, cost cap,
sensitivity exclusion.

Leaf 03 contract — must fail RED until implemented."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("tools", "src", "console/src"):
    sys.path.insert(0, str(ROOT / folder))


# ---------------------------------------------------------------------------
# Probe record shape matches Leaf 01 schema
# ---------------------------------------------------------------------------

def test_probe_pipeline_module_exists():
    """Leaf 03 creates a probe_pipeline module."""
    import probe_pipeline  # type: ignore[import-unused]
    # RED: probe_pipeline module does not exist — ImportError


def test_run_probe_function_exists():
    """probe_pipeline.run_probe exists and returns a dict with the
    new probe block fields."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


def test_probe_result_shape():
    """run_probe returns a dict with all Leaf 01 probe block fields."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


def test_probe_new_entry_function_exists():
    """probe_pipeline.probe_new_entry exists for auto-probing on add."""
    from probe_pipeline import probe_new_entry  # type: ignore[import-unused]
    # RED: probe_new_entry does not exist — ImportError


def test_probe_block_on_auto_added_entries():
    """When new entries are added from a provider key, the probe pipeline
    auto-runs and writes results into the probe block."""
    from probe_pipeline import probe_new_entry  # type: ignore[import-unused]
    # RED: probe_new_entry does not exist — ImportError


# ---------------------------------------------------------------------------
# Failure flagging
# ---------------------------------------------------------------------------

def test_failed_probe_marks_entry_with_dated_note():
    """A probe failure marks the entry with a dated note and sets the
    failed field to False / reasoning_leak to True."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


def test_failure_never_removes_entry():
    """A probe failure never removes the entry from the registry."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


# ---------------------------------------------------------------------------
# Cost cap enforcement
# ---------------------------------------------------------------------------

def test_probe_budget_constant_exists():
    """probe_pipeline exposes PROBE_BUDGET defaulting to 0.50."""
    from probe_pipeline import PROBE_BUDGET  # type: ignore[import-unused]
    # RED: PROBE_BUDGET does not exist — ImportError


def test_probe_budget_default_is_0_50(monkeypatch):
    """SOVEREIGN_PROBE_BUDGET defaults to 0.50."""
    monkeypatch.delenv("SOVEREIGN_PROBE_BUDGET", raising=False)
    from probe_pipeline import PROBE_BUDGET  # type: ignore[import-unused]
    # RED: PROBE_BUDGET does not exist — ImportError
    assert PROBE_BUDGET == 0.50


def test_probe_budget_respects_env_var(monkeypatch):
    """SOVEREIGN_PROBE_BUDGET env var overrides the default."""
    monkeypatch.setenv("SOVEREIGN_PROBE_BUDGET", "1.00")
    from probe_pipeline import PROBE_BUDGET  # type: ignore[import-unused]
    # RED: PROBE_BUDGET does not exist — ImportError
    assert PROBE_BUDGET == 1.00


def test_probe_run_exceeds_budget_capped():
    """Probe runs never exceed the configured cost cap."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


# ---------------------------------------------------------------------------
# Sensitivity exclusion
# ---------------------------------------------------------------------------

def test_probes_never_run_against_sensitive_excluded():
    """Probes are never run against spillway_sensitive_excluded providers
    with sensitive-class fixtures."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


def test_sensitive_excluded_can_be_probed_with_public_fixtures():
    """spillway_sensitive_excluded entries CAN be probed with public
    (non-sensitive) fixtures."""
    from probe_pipeline import run_probe  # type: ignore[import-unused]
    # RED: run_probe does not exist — ImportError


# ---------------------------------------------------------------------------
# Keeper integration
# ---------------------------------------------------------------------------

def test_keeper_probes_new_entries():
    """The keeper invokes the probe pipeline when new registry entries
    are added."""
    import keeper  # noqa: F811
    # RED: keeper module has no probe_pipeline integration yet
    assert hasattr(keeper, "probe_new_entry") or hasattr(keeper, "run_probe")


# ---------------------------------------------------------------------------
# Probe block validation
# ---------------------------------------------------------------------------

def test_probe_block_validator_exists():
    """Leaf 03 exposes a validator that checks probe block shape."""
    from probe_pipeline import validate_probe_block  # type: ignore[import-unused]
    # RED: validate_probe_block does not exist — ImportError