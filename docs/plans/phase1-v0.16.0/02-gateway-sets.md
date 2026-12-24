# Leaf 02 — Gateway: Model-Set Resolution + Intra-Set Failover (v0.16.0 Phase 1)

**Parent:** docs/plans/phase1-v0.16.0-master.md · **Scope:** v0.16.0 chat + tool + embeddings · **Files (3):** `src/gateway.py`, `src/tiering.py`, `tests/test_model_sets.py`

## DISPATCH INSTRUCTION
Implement this leaf in the jmason84/SovereignRouter checkout. Do NOT git commit or git add — write code, run tests, report results. The orchestrator handles git.

## Prerequisite
Leaf 01 must be merged first (registry exposes `get_model_sets()` and per-entry `capabilities`/`probe`/`modality`).

## Task 1 — Resolve sovereign/* model strings
When request `model` is `sovereign/cheap`, `sovereign/strong`, or `sovereign/premium`, resolve to that set's ordered candidate list FILTERED by: capability (the request's required capability — default `chat`; explicit `capability` header overrides), client lanes, premium gate, sensitive clearance. Existing aliases (`auto`/`cheap`/`strong`/`premium`/`code`/`long`) keep working and map onto the built-in sets.

## Task 2 — Intra-set failover
On `upstream_hang`/`upstream_slow`/429, advance within the set (cheapest-first among capable) before any cross-set escalation. Record `set_failover:<from>-><to>` in the route line. The rule-12 never-dead-end cascade and sensitivity wall bind INSIDE set resolution — a set never relaxes policy.

## Task 3 — Shadow parity
`/v1/shadow` must mirror set resolution + intra-set failover decision exactly (same model string, same capability header).

## Interface contract (to/from Leaf 01)
Consumes `registry.get_model_sets()` + per-entry `capabilities`. Exposes set resolution at the existing selection hook (`select_candidates`).

## Self-verification checklist
- [ ] `src/.venv/bin/python -m pytest tests/test_model_sets.py -q` passes
- [ ] Full suite green; no pre-existing failure
- [ ] No `print`/`TODO`/`FIXME` artifacts

## Review-agent checklist
- Set resolution order correct; intra-set failover tested; policy binding inside sets verified; shadow parity tested.
