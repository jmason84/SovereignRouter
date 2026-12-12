"""SQLite-backed quota / usage / alert store for Sovereign Router v0.5.

Adapted from the v0.3 QuotaStore concept (see spec: "Per provider account:
the provider's real rate limits (minute and day request and token windows)
stay in the quota store").

Responsibilities:
  * Provider rate-limit windows (requests/tokens per minute and per day),
    checked before a call and recorded after it.
  * The usage ledger: one row per upstream attempt outcome that carried
    usage. Estimated cost is recorded pre-call by the governor (as a
    reservation row with ``estimated=1``) and corrected post-call with the
    actual usage reported by the provider, including cached-token pricing.
  * Alert log with per-day de-duplication keys (the governor decides *when*
    to alert; this store guarantees "one alert per key per day").
  * Alert-chain poll heartbeat: n8n polls /admin/costs; the timestamp of
    the last poll backs the /health degraded flag (no poll for 30 min).
  * Manual killswitch state and the emergency paid-lane switch state.

No prompt or response text is ever stored here.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


class QuotaExceeded(Exception):
    """Raised when a provider rate-limit window would be exceeded.

    Carries the machine-readable ``reason`` used in skip-reason lists and
    the 429 error contract.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class UsageEvent:
    ts: float
    client_id: str
    provider: str
    model_id: str
    lane: str
    level: int
    task_class: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_usd: float
    estimated: bool = False
    # v0.9.1 (F-15): the posture digest aggregates sensitive serves
    # from the ledger, which requires the class on the row. Default
    # matches the pre-v0.9.1 rows the migration backfills.
    data_class: str = "internal"


@dataclass
class AttemptEvent:
    """One upstream attempt, served or failed (v0.8.0, aspect E).

    The usage ledger above only ever saw serves; failures wrote no
    rows at all, so the fleet had no failure memory (the 2026-11-09
    census: 369 attempts against one dead account). This append-only
    ledger records EVERY attempt with its pool, failure class and
    scope, plus the would_demote annotation the demotion tracker
    computed (observe-only in v0.8.0 — enforcement is decision J-2).
    No prompt text and no SERVED response text is stored; the
    classifier's signal match happens in memory and only the
    class/scope lands here. Since v0.10.1 a FAILED attempt also
    stores the upstream's error body (bounded, scrubbed — see
    error_body below): the 2026-11-25 census found failure diagnosis
    impossible without it.
    """

    ts: float
    client_id: str
    provider: str
    model_id: str
    pool_id: str
    outcome: str                       # served | failed
    status: Optional[int] = None       # upstream HTTP status; None = transport
    failure_class: Optional[str] = None
    scope: Optional[str] = None        # model | pool | account | request
    scope_target: Optional[str] = None
    would_demote: Optional[str] = None  # JSON annotation list, or None
    # Borrowed per-attempt contract (LiteLLM hook shape, 2026-11-24):
    # fallback_depth is this attempt's 0-based ordinal within its
    # logical request (0 = first upstream call, +1 per retry/fallback);
    # provider_cost_usd is the cost the PROVIDER reported for the
    # attempt when it sent one (J-3(i) capture — logging only, never
    # repriced, never read by selection); reasoning_tokens is the
    # upstream-reported hidden-reasoning token count when sent (R3).
    fallback_depth: int = 0
    provider_cost_usd: Optional[float] = None
    reasoning_tokens: Optional[int] = None
    # v0.10.1 (2026-11-25 census): the upstream error body for FAILED
    # attempts only, bounded to 500 chars and scrubbed of
    # credential-shaped material by the gateway before persistence.
    # Diagnosis fuel (the gemini thought-signature 400s were invisible
    # without it); never read by classification or selection.
    error_body: Optional[str] = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    client_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    lane TEXT NOT NULL,
    level INTEGER NOT NULL,
    task_class TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    estimated INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage_events(ts);
CREATE INDEX IF NOT EXISTS idx_usage_client_ts ON usage_events(client_id, ts);
CREATE INDEX IF NOT EXISTS idx_usage_provider_ts ON usage_events(provider, ts);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    dedup_key TEXT NOT NULL,
    message TEXT NOT NULL,
    UNIQUE(day, dedup_key)
);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS killswitch (
    client_id TEXT PRIMARY KEY,
    active INTEGER NOT NULL DEFAULT 0,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS attempt_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    client_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    pool_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    status INTEGER,
    failure_class TEXT,
    scope TEXT,
    scope_target TEXT,
    would_demote TEXT,
    fallback_depth INTEGER NOT NULL DEFAULT 0,
    provider_cost_usd REAL,
    reasoning_tokens INTEGER,
    error_body TEXT
);
CREATE INDEX IF NOT EXISTS idx_attempt_ts ON attempt_events(ts);
CREATE INDEX IF NOT EXISTS idx_attempt_provider_ts ON attempt_events(provider, ts);
CREATE INDEX IF NOT EXISTS idx_attempt_pool_ts ON attempt_events(pool_id, ts);

CREATE TABLE IF NOT EXISTS tool_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    model_id TEXT NOT NULL,
    error INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tool_outcomes_ts ON tool_outcomes(ts);
CREATE INDEX IF NOT EXISTS idx_tool_outcomes_model_ts ON tool_outcomes(model_id, ts);
"""


def _day_str(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class QuotaStore:
    """Thread-safe sqlite store. One connection, serialized by a lock —
    the gateway is a single process and request volume is small."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            # v0.9.1 (F-15) migration: usage rows gain data_class so
            # the sensitive posture digest can aggregate serves from
            # the ledger. Pre-existing rows backfill to 'internal'
            # (the column default) — their class was never recorded.
            cols = {r[1] for r in self._conn.execute(
                "PRAGMA table_info(usage_events)").fetchall()}
            if "data_class" not in cols:
                self._conn.execute(
                    "ALTER TABLE usage_events ADD COLUMN data_class "
                    "TEXT NOT NULL DEFAULT 'internal'")
            self._conn.commit()
            # Borrowed per-attempt contract (2026-11-24): attempt rows
            # gain fallback_depth / provider_cost_usd / reasoning_tokens.
            # Additive only; pre-existing rows read back with the
            # defaults (depth 0, NULL, NULL) — their depth was never
            # recorded and is not reconstructed.
            acols = {r[1] for r in self._conn.execute(
                "PRAGMA table_info(attempt_events)").fetchall()}
            if "fallback_depth" not in acols:
                self._conn.execute(
                    "ALTER TABLE attempt_events ADD COLUMN "
                    "fallback_depth INTEGER NOT NULL DEFAULT 0")
            if "provider_cost_usd" not in acols:
                self._conn.execute(
                    "ALTER TABLE attempt_events ADD COLUMN "
                    "provider_cost_usd REAL")
            if "reasoning_tokens" not in acols:
                self._conn.execute(
                    "ALTER TABLE attempt_events ADD COLUMN "
                    "reasoning_tokens INTEGER")
            # v0.10.1: failed attempts gain the bounded, scrubbed
            # upstream error body. Additive only; pre-existing rows
            # read back NULL — their bodies were discarded at record
            # time and are not reconstructed.
            if "error_body" not in acols:
                self._conn.execute(
                    "ALTER TABLE attempt_events ADD COLUMN "
                    "error_body TEXT")
            self._conn.commit()
            # First-seen timestamp drives the governor's "first 14 days"
            # fixed-threshold window (spec: runaway alarm).
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key='first_seen_ts'"
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO meta(key, value) VALUES('first_seen_ts', ?)",
                    (str(time.time()),),
                )
                self._conn.commit()

    # ------------------------------------------------------------------
    # meta helpers
    # ------------------------------------------------------------------
    def get_meta(self, key: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key=?", (key,)
            ).fetchone()
            return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._conn.commit()

    @property
    def first_seen_ts(self) -> float:
        v = self.get_meta("first_seen_ts")
        return float(v) if v else time.time()

    # ------------------------------------------------------------------
    # usage ledger
    # ------------------------------------------------------------------
    def record_usage(self, ev: UsageEvent) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO usage_events(ts, client_id, provider, model_id,"
                " lane, level, task_class, input_tokens, output_tokens,"
                " cached_tokens, cost_usd, estimated, data_class)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ev.ts, ev.client_id, ev.provider, ev.model_id, ev.lane,
                    ev.level, ev.task_class, ev.input_tokens, ev.output_tokens,
                    ev.cached_tokens, ev.cost_usd, 1 if ev.estimated else 0,
                    ev.data_class,
                ),
            )
            self._conn.commit()

    def sensitive_serves(self, since: float, until: float) -> list[dict[str, Any]]:
        """Sensitive-classified serves grouped by entry + lane
        (v0.9.1, F-15 posture digest): count + ledger cost per group,
        busiest first. Final (non-estimated) rows only."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT model_id, lane, COUNT(*) AS n, "
                "COALESCE(SUM(cost_usd),0) AS s FROM usage_events "
                "WHERE ts>=? AND ts<? AND data_class='sensitive' "
                "AND estimated=0 GROUP BY model_id, lane ORDER BY n DESC",
                (since, until),
            ).fetchall()
            return [{"model": r["model_id"], "lane": r["lane"],
                     "requests": r["n"], "cost_usd": r["s"]} for r in rows]

    def _sum(self, where: str, params: tuple, since: float, until: float,
             paid_only: bool = False) -> float:
        lane_clause = " AND lane IN ('paid','premium')" if paid_only else ""
        with self._lock:
            row = self._conn.execute(
                f"SELECT COALESCE(SUM(cost_usd),0) AS s FROM usage_events "
                f"WHERE ts>=? AND ts<? {where} {lane_clause} AND estimated=0",
                (since, until, *params),
            ).fetchone()
            return float(row["s"])

    def client_spend(self, client_id: str, since: float, until: float) -> float:
        return self._sum("AND client_id=?", (client_id,), since, until)

    def paid_spend(self, since: float, until: float,
                   client_id: Optional[str] = None) -> float:
        if client_id:
            return self._sum("AND client_id=?", (client_id,), since, until,
                             paid_only=True)
        return self._sum("", (), since, until, paid_only=True)

    def provider_spend(self, provider: str, since: float, until: float) -> float:
        return self._sum("AND provider=?", (provider,), since, until)

    def premium_stats(self, client_id: str, since: float, until: float) -> tuple[int, float]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(cost_usd),0) AS s "
                "FROM usage_events WHERE ts>=? AND ts<? AND client_id=? "
                "AND lane='premium' AND estimated=0",
                (since, until, client_id),
            ).fetchone()
            return int(row["n"]), float(row["s"])

    def level_mix(self, client_id: str, since: float, until: float) -> tuple[int, int]:
        """Return (total, level>=4 count) of *final* (non-estimated) events."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, "
                "COALESCE(SUM(CASE WHEN level>=4 THEN 1 ELSE 0 END),0) AS hi "
                "FROM usage_events WHERE ts>=? AND ts<? AND client_id=? "
                "AND estimated=0",
                (since, until, client_id),
            ).fetchone()
            return int(row["n"]), int(row["hi"])

    def costs_breakdown(self, since: float, until: float) -> dict[str, Any]:
        with self._lock:
            def grouped(col: str) -> list[dict[str, Any]]:
                rows = self._conn.execute(
                    f"SELECT {col} AS k, COUNT(*) AS n, "
                    "COALESCE(SUM(cost_usd),0) AS s FROM usage_events "
                    "WHERE ts>=? AND ts<? AND estimated=0 GROUP BY k ORDER BY s DESC",
                    (since, until),
                ).fetchall()
                return [{"key": r["k"], "requests": r["n"], "cost_usd": r["s"]}
                        for r in rows]
            total_row = self._conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(cost_usd),0) AS s "
                "FROM usage_events WHERE ts>=? AND ts<? AND estimated=0",
                (since, until),
            ).fetchone()
            free_row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM usage_events WHERE ts>=? AND ts<? "
                "AND estimated=0 AND lane IN ('private-free','public-only-free')",
                (since, until),
            ).fetchone()
            return {
                "total_requests": total_row["n"],
                "total_cost_usd": total_row["s"],
                "free_requests": free_row["n"],
                "free_share": (free_row["n"] / total_row["n"]) if total_row["n"] else 0.0,
                "by_client": grouped("client_id"),
                "by_provider": grouped("provider"),
                "by_level": grouped("level"),
                "by_lane": grouped("lane"),
            }

    def client_last_used(self) -> dict[str, float]:
        """Newest recorded request time per client (unix seconds)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT client_id, MAX(ts) AS last FROM usage_events GROUP BY client_id"
            ).fetchall()
        return {r["client_id"]: r["last"] for r in rows}

    def client_usage(self, client_id: str, since: float, until: float) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT model_id, lane, COUNT(*) AS n, "
                "COALESCE(SUM(input_tokens),0) AS it, "
                "COALESCE(SUM(output_tokens),0) AS ot, "
                "COALESCE(SUM(cached_tokens),0) AS ct, "
                "COALESCE(SUM(cost_usd),0) AS s FROM usage_events "
                "WHERE ts>=? AND ts<? AND client_id=? AND estimated=0 "
                "GROUP BY model_id, lane ORDER BY s DESC",
                (since, until, client_id),
            ).fetchall()
            return {
                "client": client_id,
                "total_cost_usd": sum(r["s"] for r in rows),
                "total_requests": sum(r["n"] for r in rows),
                "by_model": [
                    {"model": r["model_id"], "lane": r["lane"],
                     "requests": r["n"], "input_tokens": r["it"],
                     "output_tokens": r["ot"], "cached_tokens": r["ct"],
                     "cost_usd": r["s"]}
                    for r in rows
                ],
            }

    # ------------------------------------------------------------------
    # provider rate-limit windows
    # ------------------------------------------------------------------
    def window_usage(self, provider: str, since: float, until: float) -> tuple[int, int]:
        """(requests, tokens) consumed in a window, actuals only."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, "
                "COALESCE(SUM(input_tokens+output_tokens),0) AS t "
                "FROM usage_events WHERE provider=? AND ts>=? AND ts<? "
                "AND estimated=0",
                (provider, since, until),
            ).fetchone()
            return int(row["n"]), int(row["t"])

    def check_provider_limits(self, provider: str, limits: dict[str, Any],
                              est_tokens: int, now: Optional[float] = None) -> Optional[str]:
        """Return a skip reason if adding this request would breach a
        configured provider window, else None.

        ``limits`` keys (all optional): rpm, tpm, rpd, tpd.
        Spec decision: reaching a provider limit *moves traffic to the
        next model* — it never blocks the request outright.
        """
        now = now or time.time()
        if not limits:
            return None
        day_start = time.mktime(time.strptime(_day_str(now), "%Y-%m-%d"))
        if limits.get("rpm") or limits.get("tpm"):
            n, t = self.window_usage(provider, now - 60, now + 1)
            if limits.get("rpm") and n + 1 > int(limits["rpm"]):
                return "rate_limited_rpm"
            if limits.get("tpm") and t + est_tokens > int(limits["tpm"]):
                return "rate_limited_tpm"
        if limits.get("rpd") or limits.get("tpd"):
            n, t = self.window_usage(provider, day_start, now + 1)
            if limits.get("rpd") and n + 1 > int(limits["rpd"]):
                return "rate_limited_rpd"
            if limits.get("tpd") and t + est_tokens > int(limits["tpd"]):
                return "rate_limited_tpd"
        return None

    # ------------------------------------------------------------------
    # attempt ledger (v0.8.0): every upstream attempt, incl. failures
    # ------------------------------------------------------------------
    def record_attempt(self, ev: AttemptEvent) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO attempt_events(ts, client_id, provider,"
                " model_id, pool_id, outcome, status, failure_class,"
                " scope, scope_target, would_demote, fallback_depth,"
                " provider_cost_usd, reasoning_tokens, error_body)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ev.ts, ev.client_id, ev.provider, ev.model_id,
                    ev.pool_id, ev.outcome, ev.status, ev.failure_class,
                    ev.scope, ev.scope_target, ev.would_demote,
                    ev.fallback_depth, ev.provider_cost_usd,
                    ev.reasoning_tokens, ev.error_body,
                ),
            )
            self._conn.commit()

    def attempts_since(self, since: float) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, client_id, provider, model_id, pool_id,"
                " outcome, status, failure_class, scope, scope_target,"
                " would_demote, fallback_depth, provider_cost_usd,"
                " reasoning_tokens, error_body"
                " FROM attempt_events WHERE ts>=?"
                " ORDER BY id ASC", (since,),
            ).fetchall()
            return [dict(r) for r in rows]

    def failure_rollup(self, since: float, until: float) -> dict[str, Any]:
        """Attempt-failure aggregates for the governor's daily
        failure_rollup_digest (v0.10.1): entry_missing totals with
        top models, pool-scope congested totals with top pools, and
        the request_fault total, over [since, until). v0.12.0 adds
        upstream_hang totals with top models (issue #35); v0.13.0
        adds upstream_slow totals the same way."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT failure_class, scope, scope_target, model_id,"
                " COUNT(*) AS n FROM attempt_events"
                " WHERE outcome='failed' AND ts>=? AND ts<?"
                " GROUP BY failure_class, scope, scope_target, model_id",
                (since, until),
            ).fetchall()
        em_total = 0
        em_models: dict[str, int] = {}
        pool_total = 0
        pool_targets: dict[str, int] = {}
        rf_total = 0
        hang_total = 0
        hang_models: dict[str, int] = {}
        slow_total = 0
        slow_models: dict[str, int] = {}
        for r in rows:
            n = int(r["n"])
            if r["failure_class"] == "entry_missing":
                em_total += n
                em_models[r["model_id"]] = \
                    em_models.get(r["model_id"], 0) + n
            elif r["failure_class"] == "congested" \
                    and r["scope"] == "pool":
                pool_total += n
                tgt = r["scope_target"] or "?"
                pool_targets[tgt] = pool_targets.get(tgt, 0) + n
            elif r["failure_class"] == "request_fault":
                rf_total += n
            elif r["failure_class"] == "upstream_hang":
                hang_total += n
                hang_models[r["model_id"]] = \
                    hang_models.get(r["model_id"], 0) + n
            elif r["failure_class"] == "upstream_slow":
                slow_total += n
                slow_models[r["model_id"]] = \
                    slow_models.get(r["model_id"], 0) + n
        top = lambda d: sorted(d.items(), key=lambda kv: -kv[1])[:3]  # noqa: E731
        return {
            "entry_missing_total": em_total,
            "entry_missing_models": top(em_models),
            "pool_congested_total": pool_total,
            "pool_congested_targets": top(pool_targets),
            "request_fault_total": rf_total,
            "upstream_hang_total": hang_total,
            "upstream_hang_models": top(hang_models),
            "upstream_slow_total": slow_total,
            "upstream_slow_models": top(slow_models),
        }

    def attempt_counts(self, since: float) -> dict[str, int]:
        """Outcome counts for quick health reads: served / failed /
        per failure class."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT outcome, failure_class, COUNT(*) AS n"
                " FROM attempt_events WHERE ts>=?"
                " GROUP BY outcome, failure_class", (since,),
            ).fetchall()
            out: dict[str, int] = {}
            for r in rows:
                key = r["outcome"] if r["failure_class"] is None \
                    else f"{r['outcome']}:{r['failure_class']}"
                out[key] = int(r["n"])
            return out

    # ------------------------------------------------------------------
    # tool-outcome ledger (v0.10.2): judged tool turns per entry
    # ------------------------------------------------------------------
    # One row per JUDGED tool turn: when a tool-loop continuation
    # request arrives, its trailing tool results judge the previous
    # serve (error or clean) and the gateway records the outcome
    # against the model that served it. This is the production
    # tool-error signal the owner ruled (2026-11-27) may feed
    # tool-bearing selection (see toolstats.ToolErrorTracker).
    # Bounded by construction: rows older than the tracker's window
    # are pruned on write, and the fleet judges ~hundreds of turns a
    # day. No prompt or response text — model id, timestamp, flag.
    def record_tool_outcome(self, model_id: str, error: bool,
                            ts: Optional[float] = None,
                            prune_before: Optional[float] = None) -> None:
        ts = ts or time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO tool_outcomes(ts, model_id, error)"
                " VALUES(?,?,?)",
                (ts, model_id, 1 if error else 0),
            )
            if prune_before is not None:
                self._conn.execute(
                    "DELETE FROM tool_outcomes WHERE ts<?",
                    (prune_before,),
                )
            self._conn.commit()

    def tool_outcome_stats(self, since: float,
                           until: float) -> dict[str, dict[str, int]]:
        """{model_id: {samples, errors}} over [since, until)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT model_id, COUNT(*) AS n,"
                " COALESCE(SUM(error),0) AS e FROM tool_outcomes"
                " WHERE ts>=? AND ts<? GROUP BY model_id",
                (since, until),
            ).fetchall()
            return {r["model_id"]: {"samples": int(r["n"]),
                                    "errors": int(r["e"])}
                    for r in rows}

    # ------------------------------------------------------------------
    # stream-abort cooldowns (v0.8.2, F-11)
    # ------------------------------------------------------------------
    # A streaming attempt that aborts mid-stream (transport drop, or
    # the gateway's first-chunk / stall bounds) puts its entry on a
    # bounded cooldown so the client's automatic retry — a NEW request
    # — does not re-pick the same stalling entry (the F-11 incident:
    # three consecutive 502s on zai/glm-4.5-flash because v0.8.0's
    # ledger recorded the failures but selection never read them).
    # Persisted in the meta table: durable across gateway restarts,
    # self-healing by timestamp comparison, no schema change.
    def set_stream_cooldown(self, model_id: str, until_ts: float) -> None:
        self.set_meta(f"stream_cooldown:{model_id}", str(until_ts))

    def stream_cooldown_until(self, model_id: str) -> Optional[float]:
        v = self.get_meta(f"stream_cooldown:{model_id}")
        return float(v) if v else None

    def clear_stream_cooldown(self, model_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM meta WHERE key=?",
                (f"stream_cooldown:{model_id}",),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # alerts (de-duplicated per day by the governor's dedup key)
    # ------------------------------------------------------------------
    def add_alert(self, kind: str, scope: str, dedup_key: str, message: str,
                  now: Optional[float] = None) -> bool:
        """Insert an alert; returns True if it is new today."""
        now = now or time.time()
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO alerts(ts, day, kind, scope, dedup_key, message)"
                    " VALUES(?,?,?,?,?,?)",
                    (now, _day_str(now), kind, scope, dedup_key, message),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def alerts_since(self, since: float) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, kind, scope, message FROM alerts WHERE ts>=? "
                "ORDER BY ts ASC", (since,),
            ).fetchall()
            return [dict(r) for r in rows]

    def alerts_after(self, after_id: int) -> list[dict[str, Any]]:
        """Pulled-alerts outbox (ported from the parallel GitHub build,
        2026-11-02 convergence): alerts with id > ``after_id``, in id
        order, so an n8n poller can checkpoint by id instead of time."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, kind, scope, message FROM alerts "
                "WHERE id>? ORDER BY id ASC", (after_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # alert-chain heartbeat (n8n poll of /admin/costs)
    # ------------------------------------------------------------------
    def record_poll(self, now: Optional[float] = None) -> None:
        self.set_meta("last_poll_ts", str(now or time.time()))

    def last_poll_ts(self) -> Optional[float]:
        v = self.get_meta("last_poll_ts")
        return float(v) if v else None

    # ------------------------------------------------------------------
    # killswitch + emergency switch state
    # ------------------------------------------------------------------
    def set_killswitch(self, client_id: str, active: bool) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO killswitch(client_id, active, updated_ts)"
                " VALUES(?,?,?) ON CONFLICT(client_id) DO UPDATE SET"
                " active=excluded.active, updated_ts=excluded.updated_ts",
                (client_id, 1 if active else 0, time.time()),
            )
            self._conn.commit()

    def killswitch_active(self, client_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT active FROM killswitch WHERE client_id=?", (client_id,)
            ).fetchone()
            return bool(row and row["active"])

    def set_emergency_cleared_day(self, day: str) -> None:
        self.set_meta("emergency_cleared_day", day)

    def emergency_cleared_today(self, now: Optional[float] = None) -> bool:
        return self.get_meta("emergency_cleared_day") == _day_str(now or time.time())
