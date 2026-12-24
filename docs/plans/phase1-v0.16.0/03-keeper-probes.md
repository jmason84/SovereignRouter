# Leaf 03 — Keeper: Automated Probe Pipeline (v0.16.0 Phase 1)

**Parent:** docs/plans/phase1-v0.16.0-master.md · **Scope:** chat + tool + embeddings · **Files (3):** integrate `tools/quality_battery.py` + `tools/tooling_battery.py`, keeper entrypoint, `tests/test_probe_pipeline.py`

## DISPATCH INSTRUCTION
Implement this leaf in the jmason84/SovereignRouter checkout. Do NOT git commit or git add — write code, run tests, report results. The orchestrator handles git.

## Prerequisite
Leaf 01 must be merged first (entry `probe` block exists).

## Task 1 — Probe on new entries
When new registry entries are added (from any provider key), auto-run the battery: JSON compliance probe, tool-call execution probe (real call vs hallucinated text), reasoning-token leak detection, TTFT + sustained TPS. Write results into the entry's `probe` block. Catalog-driven capability tagging for non-chat (embeddings tagged from provider metadata, not probed) — selective probe only.

## Task 2 — Failure flagging
A probe failure marks the entry with a dated note (existing convention) and `probe.<field> = false` / `reasoning_leak = true`. Never removes the entry.

## Task 3 — Cost guard + sensitivity
Probes capped per run (default $0.50/run, configurable env `SOVEREIGN_PROBE_BUDGET`). Never run probes against `spillway_sensitive_excluded` providers with sensitive-class fixtures.

## Interface contract
Populates each entry's `probe` block per Leaf 01 schema. Consumes provider keys from `keys/` (mode-600, never in repo/logs).

## Self-verification checklist
- [ ] `src/.venv/bin/python -m pytest tests/test_probe_pipeline.py -q` passes
- [ ] Full suite green; no pre-existing failure
- [ ] No `print`/`TODO`/`FIXME` artifacts

## Review-agent checklist
- Probe record shape matches Leaf 01; failure flagging; cost cap enforcement; mock-upstream e2e.
