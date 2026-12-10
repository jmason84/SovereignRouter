"""Free-pool guard (shadow by default).

Shared free pools (OpenRouter's account-level ``:free`` pool, Cloudflare's
neuron pool) are one allowance for every client. A batch client such as
n8n, running thousands of level-1 turns a day, can drain a pool that the
interactive agents (Hermes, OpenClaw) are waiting on. This guard lets a
*batch* client step aside from a pool only while that pool is under
pressure, so free capacity is never wasted while it is plentiful.

A pool is under pressure when either:
  * it has a known daily request budget and today's served requests
    (UTC day) have reached ``PRESSURE_FRACTION`` of it, or
  * it returned ``PRESSURE_CONGESTED`` or more ``congested`` failures in
    the last ``PRESSURE_WINDOW_S`` seconds.

Interactive clients are never held back. The guard only reads the
existing ``attempt_events`` ledger (no schema change, no prompt text),
caches for ``CACHE_S`` seconds, and fails open: any read error means "no
pressure". Modes (env ``SOVEREIGN_POOL_GUARD``): ``off``, ``shadow``
(default: count what would be skipped, route unchanged) and ``enforce``.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

from quota import QuotaStore

# Known daily request budgets for shared free pools. Cloudflare is
# denominated in neurons, which the ledger does not record, so it relies
# on the congestion signal alone.
POOL_REQUEST_BUDGETS: dict[str, int] = {
    "openrouter-free": 1000,
}
PRESSURE_FRACTION = 0.70
PRESSURE_WINDOW_S = 600.0
PRESSURE_CONGESTED = 3
CACHE_S = 15.0
MODES = ("off", "shadow", "enforce")


def parse_mode(value: Optional[str]) -> str:
    v = (value or "shadow").strip().lower()
    return v if v in MODES else "shadow"


def _utc_day_start(now: float) -> float:
    dt = datetime.fromtimestamp(now, tz=timezone.utc)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


class PoolGuard:
    def __init__(self, store: QuotaStore, mode: str = "shadow",
                 budgets: Optional[dict[str, int]] = None,
                 cache_s: float = CACHE_S) -> None:
        self.store = store
        self.mode = parse_mode(mode)
        self.budgets = dict(POOL_REQUEST_BUDGETS if budgets is None else budgets)
        self.cache_s = cache_s
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self.would_skip: dict[str, int] = {}
        self.skipped: dict[str, int] = {}

    # -- pressure -------------------------------------------------------
    def pressure(self, pool_id: str, now: Optional[float] = None) -> dict[str, Any]:
        now = now or time.time()
        hit = self._cache.get(pool_id)
        if hit and now - hit[0] < self.cache_s:
            return hit[1]
        info: dict[str, Any] = {"pressured": False, "reason": ""}
        try:
            rows = self.store.attempts_since(_utc_day_start(now))
            served = sum(1 for r in rows
                         if r["pool_id"] == pool_id and r["outcome"] == "served")
            budget = self.budgets.get(pool_id)
            recent = sum(1 for r in rows
                         if r["pool_id"] == pool_id
                         and r["failure_class"] == "congested"
                         and r["ts"] >= now - PRESSURE_WINDOW_S)
            info.update(served_today=served, budget=budget,
                        congested_recent=recent)
            if budget and served >= PRESSURE_FRACTION * budget:
                info.update(pressured=True, reason="budget_fraction")
            elif recent >= PRESSURE_CONGESTED:
                info.update(pressured=True, reason="congestion")
        except Exception:  # noqa: BLE001 — a guard must never break serving
            info = {"pressured": False, "reason": "read_error"}
        self._cache[pool_id] = (now, info)
        return info

    # -- decision -------------------------------------------------------
    def hold_back(self, *, pool_id: str, pool_role: str,
                  now: Optional[float] = None) -> bool:
        """True if this request should skip the pool. In shadow mode this
        only counts and returns False."""
        if self.mode == "off" or pool_role != "batch":
            return False
        if not self.pressure(pool_id, now)["pressured"]:
            return False
        if self.mode == "shadow":
            self.would_skip[pool_id] = self.would_skip.get(pool_id, 0) + 1
            return False
        self.skipped[pool_id] = self.skipped.get(pool_id, 0) + 1
        return True

    def health(self) -> dict[str, Any]:
        return {"mode": self.mode,
                "would_skip": dict(self.would_skip),
                "skipped": dict(self.skipped)}
