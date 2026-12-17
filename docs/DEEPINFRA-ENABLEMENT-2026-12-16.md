# DeepInfra enablement pass — 2026-12-16

Owner order 2026-12-16 22:02 MST, same night as the OpenRouter
enablement pass and the v0.15.2 never-dead-end cascade.
DeepInfra is the cleared sensitive provider (cleared fleet-wide
2026-12-16, closing F-15), so its enabled catalog is the sensitive
bench depth. Live-registry change only; no gateway version bump
(production remains v0.15.2). This pass lives in the live registry
file, not in `src/registry.json` — the live-vs-seed reconciliation
remains owed (see ROUTING-PRINCIPLES rule 9).

## What changed

- Fresh DeepInfra catalog: 164 models. Categorized against the live
  registry (502 entries / 389 enabled after the OpenRouter pass;
  DeepInfra 14 / 9): 81 chat candidates (77 unregistered, 4
  registered-disabled); excluded 57 non-chat (embeddings/image/
  video), 16 specialty (TTS/STT), 1 safety (Llama-Guard), 3
  dated-snapshot duplicates. One registered entry delisted upstream
  (`deepinfra/qwen3-coder-30b`) — stays disabled, dated note.
- 78 targets probed direct (chat + tool-call, two rounds):
  **77 verified**, all tool-bearing. `tencent/Hy4` 429 both rounds
  ("Model busy") — not enabled. Probe spend **$0.0529**.
- **73 new entries + 4 re-enabled** (the Nov 27 import cohort:
  deepseek-v4.1-flash, qwen3-coder-480b-turbo, kimi-k2.6,
  nemotron-3-ultra). Live registry now **575 entries / 466
  enabled**; DeepInfra **87 / 86** (was 14 / 9).
- Sensitive bench depth: **64 enabled DeepInfra models with context
  ≥200k, 31 ≥1M, 80 tool-bearing**, all inside the wall (cleared
  provider, no F-15 alert). Cheapest 1M-context rungs: hy4-flash,
  inkling-2-mini, qwen4-35b-a3b, mimo-v2.6-flash, qwen3.8-flash,
  glm-5.3-flash, deepseek-v4.1-flash. Flagships reachable inside
  the wall include claude-haiku-4-5/sonnet-5/opus-5/fable-5,
  gemini-3.1-pro, kimi-k3, glm-5.3, deepseek-v4-pro.
- Stamping: lane paid, `sensitive_cleared: true`, not
  spillway-excluded; prices/context from the fresh catalog
  (`price_confidence: seeded`, `verified_until 2027-01-15`);
  quality labeled seeds; `supports_tools` from probe evidence; no
  tooling scores (battery only).
- **Keeper flag repair (3 entries):** mistral-nemo-instruct-2407,
  nvidia-nemotron-3.5-lightning,
  mistral-small-3.2-24b-instruct-2506 carried keeper-default
  `spillway_sensitive_excluded` (one also `public_data_only`). The
  exclusion flag bars sensitive serves in every pass except the
  last-resort rung, so they were unreachable for sensitive traffic
  despite the fleet-wide clearance. Flags removed,
  `sensitive_cleared` set, base quality classes completed, dated
  notes appended.
- Registry swap: md5-verified backup
  (`registry.json.bak-20261216-pre-di-enablement`), installed
  10001:10001, gateway restarted, /health v0.15.2 /
  registry_models 575. Invariant battery against the new file:
  0 violations introduced, 3 fixed; 79 pre-existing live-file
  violations (keeper/cutover debt) remain owed a cleanup pass.

## Verification

Temp probe client (hermes-identical policy, removed after, key
shredded):

- 10/10 pinned smokes 200 with pin honored (served model = entry
  model string), including the 4 re-enabled and a keeper-repaired
  entry.
- Normal auto turn served free.
- Sensitive turn pinned to newly enabled deepinfra/kimi-k2.6: 200,
  ledger data_class=sensitive, escalated false.
- Sensitive 119,665-token auto turn served by
  deepinfra/nvidia-nemotron-3.5-lightning — keeper-repaired this
  pass, previously barred from sensitive traffic. No
  `sensitive_no_cleared_provider` alert fired.
- Suite 1601 passed locally (11 test_provider_wizard errors are the
  known local TCP-env exclusion; CI authoritative). No code
  changed in this pass.

## Remainders

- Live-575 vs git-seed-170 registry reconciliation.
- 79 pre-existing live-registry invariant violations cleanup.
- tencent/Hy4 retry when upstream capacity frees.
- Tooling/LC battery measurement for the 77 newly enabled (quality
  is seeds until measured).
