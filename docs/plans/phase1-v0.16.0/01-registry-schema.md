# Leaf 01 — Registry Schema: Model Sets & Capability Metadata (v0.16.0 Phase 1)

**Parent:** docs/plans/phase1-v0.16.0-master.md · **Scope:** chat + tool + embeddings foundation · **Files (3):** `src/registry.py`, `src/registry.json` (seed), `tests/test_registry_schemasets.py`

## DISPATCH INSTRUCTION
Implement this leaf in the jmason84/SovereignRouter checkout. Do NOT git commit or git add — write code, run tests, report results. The orchestrator handles git.

## Task 1 — Extend per-entry schema
Add to each registry entry (in `src/registry.py` load + `src/registry.json` seed):
- `capabilities`: list of strings from the canonical set `["chat", "tool_calling", "embeddings"]` (values reserved but unused: `tts`, `stt`, `video_gen`).
- `probe`: nested object `{tool_call_ok: bool, json_ok: bool, reasoning_leak: bool, ttft_ms: int, tps: float, probed_at: str}` — all optional; absent = unprobed.
- `modality`: string, default `"chat"`.
Seeds: entries that already pass `supports_tools` get `capabilities: ["chat", "tool_calling"]`; others get `["chat"]`. No existing field may be removed.

## Task 2 — Top-level model_sets block
Add top-level `model_sets` in registry.json with exactly three entries, each `{selection_policy: str, capabilities: [str]}`:
- `sovereign/cheap`: `selection_policy: "free_first"`, `capabilities: ["chat", "embeddings"]`
- `sovereign/strong`: `selection_policy: "quality_first"`, `capabilities: ["chat", "tool_calling"]`
- `sovereign/premium`: `selection_policy: "premium_only"`, `capabilities: ["chat", "tool_calling"]`

## Task 3 — Backward-compat defaults
`src/registry.py` must load entries missing `capabilities`/`probe`/`modality` with defaults (chat-only, unprobed). Unknown set name in `model_sets` or unknown capability value → load-time error. Existing test premises must NOT break.

## Interface contract (exposed to Leaves 02/03/04)
- `registry.get_model_sets() -> dict[str, {selection_policy, capabilities}]`
- Each entry exposes `.capabilities` (list), `.probe` (dict or None), `.modality` (str).

## Self-verification checklist
- [ ] `src/.venv/bin/python -m pytest tests/test_registry_schemasets.py -q` passes
- [ ] Full suite: `src/.venv/bin/python -m pytest tests/ -q` — no pre-existing failure
- [ ] No `print`/`TODO`/`FIXME` artifacts

## Review-agent checklist
- Schema additions default-safe; seed updated; unknown-set rejection tested; existing premises green.
