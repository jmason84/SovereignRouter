# Leaf 00T — Test Gate: RED-First Unit + E2E Suite (v0.16.0 Phase 1)

**Parent:** docs/plans/phase1-v0.16.0-master.md · **Files (up to 4):** tests for Leaves 01–04 · **Runs BEFORE any implementation dispatch.**

## DISPATCH INSTRUCTION
Write tests ONLY — no implementation. Each test must fail RED for missing-implementation reasons (import/schema errors expected). Do NOT git commit — orchestrator commits the gate after validation.

## Coverage matrix (feature → unit → e2e)
| Feature | Unit test | E2E |
|---|---|---|
| Registry schema: capabilities/probe/modality defaults | `tests/test_registry_schemasets.py` | — |
| model_sets top-level + unknown-set rejection | `tests/test_registry_schemasets.py` | — |
| Set resolution + capability filter | `tests/test_model_sets.py` | `/v1/shadow` parity check |
| Intra-set failover | `tests/test_model_sets.py` | mock-upstream failover e2e |
| Probe pipeline record shape + cost cap | `tests/test_probe_pipeline.py` | mock-upstream battery e2e |
| Console wizard flow + key perms | `tests/test_console_wizard.py` | wizard API flow |

## Requirements
- One RED test file per implementation leaf (four files), named as listed.
- Each file: import-free assertions on schema/behavior the future implementation must satisfy — must fail now for missing-implementation reasons (not trivial always-pass).
- `src/.venv/bin/python -m pytest tests/ -q` fails on these new files ONLY if implementation absent; pre-existing suite stays green.

## Review-agent checklist (control agent validates in-session)
- Every matrix row has a test. No trivial always-pass tests. Tests fail RED for the right reason.
- Once validated: orchestrator commits this gate, marks branch `TESTS_VALIDATED`; implementation leaves 01–04 may then dispatch (parallel across branches; 02/03/04 wait on 01).
