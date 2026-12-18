# Phase 1 Plan — Automated Discovery, Probing & Model Sets (v0.16.0)

**Status:** DRAFT — awaiting Jordan's approval before execution dispatch.
**Parent spec:** `docs/ROADMAP-v0.16.0.md` (commit `ab47959`) · Drive SPEC doc `1zDvwF9AuPmLLEAqIe9arOeX7nl5cWjocJSiHx7Uyj7U` · vault proposal `prop-26186f006c034480`.

## Goal
Turn "paste an API key" into "a categorized, probe-verified model registry with intent-based sets" — the backend half of the commercial product.

## Prerequisite gate (hard)
- **P0 — Registry reconciliation:** live-575 vs git-seed-170 must be reconciled BEFORE any registry schema change lands (standing remainder, both Dec 16 enablement records). Until then, Phase 1 schema work targets the seed with a migration path for the live file.
- **P1 — Scope decision (Jordan):** embeddings/audio (TTS/STT) in or out for v0.16.0. Recommendation: **out** — chat-completions only. TTS/STT are binary-output modalities that don't fit the text-cascade/failover model and would need a separate subsystem; embeddings are a cheap passthrough that can ride later as Phase 1.5. Registry schema gets a `modality` field now so the decision stays reversible.

## Leaf decomposition (one agent each, ≤3 files, Python-only)

### Leaf 01 — Registry schema: model sets + probe metadata
- Files: `src/registry.py`, `src/registry.json` (seed), `tests/test_registry_schema.py`
- Add per-entry fields: `sets` (list of curated-set membership), `probe` (nested: `tool_call_ok`, `json_ok`, `reasoning_leak`, `ttft_ms`, `tps`, `probed_at`), `modality` (default `chat`).
- Add top-level `model_sets` block: `sovereign/cheap`, `sovereign/strong`, `sovereign/premium` — each a named group with selection policy (`free_first`, `quality_first`, `premium_only`).
- Backward compat: entries without `probe`/`sets` load with defaults; no existing premise breaks.
- Tests: schema load, defaults, unknown-set rejection, migration fixture.

### Leaf 02 — Gateway: set resolution + intra-set failover
- Files: `src/gateway.py`, `src/tiering.py`, `tests/test_model_sets.py`
- Resolve `sovereign/cheap|strong|premium` model strings (request `model` field) to their set's ordered candidate list; existing aliases (`auto`/`cheap`/`strong`/`premium`/`code`/`long`) keep working unchanged and map onto the built-in sets.
- Intra-set failover: on `upstream_hang`/`upstream_slow`/429, advance within the set before any cross-set escalation; record `set_failover:<from>-><to>` in the route line.
- Sensitivity wall, premium gate, and rule-12 cascade bind INSIDE set resolution — sets never relax policy.
- `/v1/shadow` mirrors set resolution exactly.
- Tests: resolution order, failover-within-set, policy binding, shadow parity.

### Leaf 03 — Keeper: automated probe pipeline
- Files: `tools/quality_battery.py` + `tools/tooling_battery.py` (integrate, not rewrite), keeper entrypoint, `tests/test_probe_pipeline.py`
- On new registry entries (from any provider key), run the battery automatically: JSON compliance probe, tool-call execution probe (real call vs hallucinated text), reasoning-token leak detection, TTFT + sustained TPS measurement.
- Write results into the entry's `probe` block; flag failures with dated notes (existing convention).
- Cost guard: probes capped per run (default $0.50/run, configurable), never run against `spillway_sensitive_excluded` providers with sensitive-class fixtures.
- Tests: probe record shape, failure flagging, cost cap enforcement, mock-upstream e2e.

### Leaf 04 — Console: onboarding wizard (backend half)
- Files: `console/src/` (provider wizard extension), `console/README.md`
- Extend the v0.15.1 provider wizard: paste key → fetch catalog → show probe queue with live progress → auto-add passing models with categorization badges.
- Key handling follows the standing convention: mode-600 files under `secrets/`, never in logs/repo.
- Tests: wizard API flow, key file permissions, catalog diff correctness.

### Test gate (runs before implementation dispatch)
- `00T-` leaf: full pytest suite for Leaves 01–04 written RED-first, validated by the control agent, committed before any implementation leaf dispatches (tests-first-gate recipe).

## Execution order
```
P0 reconciliation + P1 scope decision (Jordan)
  → 00T test gate
    → 01 (schema) ──┬→ 02 (gateway) [needs 01]
                    └→ 03 (keeper probes) [needs 01]
    → 04 (console wizard) [parallel with 02/03, needs 01]
  → integration review → VM103 canary 48h soak → production
```

## What Phase 1 does NOT include
- Multi-tenant billing/signup (Phase 2+)
- No-code UX overhaul (Phase 3) — Leaf 04 is backend/API only
- Embeddings/audio endpoints (pending P1 decision; schema field reserved)

## Completion Tracking Table
| Leaf | Status | Notes |
|---|---|---|
| P0 reconciliation | PENDING | standing remainder |
| P1 scope decision | PENDING | Jordan: embeddings/audio in or out |
| 00T test gate | PENDING | |
| 01 registry schema | PENDING | |
| 02 gateway sets | PENDING | needs 01 |
| 03 keeper probes | PENDING | needs 01 |
| 04 console wizard | PENDING | needs 01 |
