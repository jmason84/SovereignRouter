# Leaf 04 — Console: Onboarding Wizard (Backend Half) (v0.16.0 Phase 1)

**Parent:** docs/plans/phase1-v0.16.0-master.md · **Scope:** chat + tool + embeddings · **Files (3):** `console/src/` provider-wizard extension, `console/README.md`, `tests/test_console_wizard.py`

## DISPATCH INSTRUCTION
Implement this leaf in the jmason84/SovereignRouter checkout. Do NOT git commit or git add — write code, run tests, report results. The orchestrator handles git.

## Prerequisite
Leaf 01 must be merged first (entry `capabilities` + `probe` blocks; registry auto-add entrypoint).

## Task 1 — Extend provider wizard
Extend the v0.15.1 provider wizard flow: paste API key → fetch catalog → show probe queue with live progress → auto-add passing models with capability badges (Tool-Proven / Slow Dribbler / Reasoning Leak). Backend/API only (no-coded UI is Phase 3).

## Task 2 — Key handling
API keys written as mode-600 files under `secrets/` (matching provider keys convention); never in logs, repo, or API responses. No `*_API_KEY` env.

## Task 3 — Test flow
Test the wizard API flow: catalog diff correctness, probe queue pipelining, auto-add of passing models, key-file permission enforcement.

## Interface contract
Consumes Leaf 01 auto-add + Leaf 03 probe pipeline. Exposes wizard endpoints under the console's existing admin auth.

## Self-verification checklist
- [ ] `src/.venv/bin/python -m pytest tests/test_console_wizard.py -q` passes
- [ ] Full suite green; no pre-existing failure
- [ ] No `print`/`TODO`/`FIXME` artifacts

## Review-agent checklist
- Wizard flow end-to-end; key-file perms mode-600; no secret leakage in API/logs.
