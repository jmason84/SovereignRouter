# OpenRouter enablement pass — execution record (2026-12-16)

Owner order 2026-12-16 21:49 MST: "Run the OpenRouter enablement
pass: probe and enable what's verified." Documentation in Drive +
GitHub per standing order the same night.

## Baseline correction (read first)

The first counts reported to Jordan that night — OpenRouter 8
enabled / 334 disabled, registry 80 enabled — were wrong. They
counted only entries carrying an explicit `enabled: true`; entries
with no `enabled` key are live. Corrected baseline before the pass:
**live registry 502 entries / 125 enabled / 377 disabled;
OpenRouter 342 entries / 21 enabled / 321 disabled** (11
public-only-free, 9 paid, 1 private-free). Jordan's observation
still held in substance: OpenRouter's catalog lists ~441 models,
the router could use 21 of them.

## Categorization

Fresh OpenRouter catalog pull: 441 models. The 321 disabled
OpenRouter registry entries categorized against it:

- 268 candidates (in catalog, not excluded)
- 23 excluded-alias-batch (`~vendor/model-latest` aliases, Dec 9 criteria)
- 15 delisted (absent from the fresh catalog, incl.
  `openrouter/flint-free`, `openrouter/dots-3-note-preview-free`,
  `openrouter/north-mini-code-free`)
- 5 excluded-nsfw-rp, 5 excluded-specialty-search,
  2 excluded-specialty-safety (Dec 9 criteria)
- 3 curated-disabled (prior dated disables; re-probed)

## Probes

Direct OpenRouter API probes (key in-process only, never printed):
271 round-1 chat probes (plus tool probes where the catalog asserts
tools), 12 round-2 re-probes. Enablement criterion: chat probe 200
with content (retry included). **264 models passed and were
enabled.** Probe spend **$0.3837** accounted (sum of per-probe
costs in the probe records $0.3672 chat+tool, remainder retries).

Each enabled entry: lane paid (all 264; no `:free` routes among
them), `spillway_sensitive_excluded: true`,
`quota_pool_id: openrouter-paid`, prices/context refreshed from the
fresh catalog (`price_confidence: seeded`, verified 2026-12-16,
`verified_until` 2027-01-15), quality scores labeled SEEDS (chat/
reasoning 4 if blended catalog price ≥$3/M else 3, code 4 for
coder-class ids, long-context 5/4/3/2 at 500k/200k/100k context),
`supports_tools` from the tool probe where run, tooling score
unmeasured pending battery. Enablement note appended in-entry.

57 OpenRouter entries remain disabled, each with a dated reason
in-entry: 23 alias-batch, 15 delisted, 5 nsfw-rp, 5 specialty-
search, 2 specialty-safety, 2 curated-disabled (gemma-4-31b-free,
gemma-4-26b-free — re-probes did not pass), 5 candidates whose
probes failed (gemini-2.5-pro-preview 404 no-provider,
ling-3.2-air length-no-content, relace-apply-3 400,
scaledown/extract 400 schema-required, hy-mt2-30b-a3b 429).

## The public_data_only defect (found in verification, fixed same night)

First pinned router smokes after enablement served the free
nemotron route for every pin — the pins were being blocked.
Cause: 263 of the 264 newly enabled entries carried
`public_data_only: true` from the Dec 15 catalog cutover import.
`build_candidates` skips `public_data_only` entries for any
non-public data class with **no last-resort exception**, and every
production client defaults to internal (the sensitivity scan only
upgrades to sensitive, never public). As landed, the 264 were
unreachable for all real traffic — inventory, not capacity, the
exact failure Jordan called out.

Fix, same night, matching the standing convention (every other
provider's enabled paid entries are `public_data_only: false`;
sensitive wall carried by `spillway_sensitive_excluded`):
`public_data_only` set false on the 263 (kimi-k2.6 already false).
Sensitive posture unchanged — all 264 remain
`spillway_sensitive_excluded`, so sensitive turns still cannot
touch them outside the rule-12 last-resort rung. Backup
`registry.json.bak-20261216-pre-pdo-fix` (md5 7f79a09d…) beside the
pre-enablement backup `registry.json.bak-20261216-pre-or-enablement`
(md5 aff9e0b1…) in the live store dir on VM103; owner/mode
preserved (10001:10001, 644); gateway restarted, healthy.

Observation left standing: 3 baseline enabled OpenRouter paid
entries still carry `public_data_only: true` and are equally
unreachable for internal clients. Not touched tonight (not part of
this pass); named here so it isn't silent.

## Live state after the pass

**Registry 502 entries / 389 enabled / 113 disabled. OpenRouter
342 entries / 285 enabled** (273 paid, 11 public-only-free, 1
private-free) / 57 disabled. Gateway v0.15.2, alert chain ok.

## Verification (temp probe client, hermes-identical policy, removed after, key shredded)

- Pinned smokes, unique prompt per model, 10 newly enabled paid
  models across vendors (deepseek-chat, qwen3-32b, claude-haiku-4.5,
  gpt-5-nano, gemini-3.5-flash, llama-3.3-70b-instruct, kimi-k3,
  glm-5.2, mistral-small-2603, command-a): **10/10 served the
  pinned model, 200, content ok.** Three reasoning models
  (qwen3-32b, gpt-5-nano, glm-5.2) first returned
  length-no-content at max_tokens=16 and the cascade correctly
  escalated to free; re-pinned at max_tokens=512, all three served
  the pin.
- Normal turn (unknown model string, Hermes shape): 200 via free
  nemotron-3-ultra.
- Sensitive long-context shape: 113,448 prompt tokens with a
  credential-shaped trigger (assembled programmatically) → 200 via
  deepinfra/deepseek-v4-flash-0731, the cleared rung. Ledger row:
  data_class sensitive, level 4.
- Full test suite: **1574 passed** (provider-wizard tests excluded
  locally for the known VM TCP-permission environment issue; CI
  runs the full suite). Invariant premises pin the git seed
  (170 entries / 105 enabled) and are unchanged — see remainders.

## Honest scope note

This pass deepens the public/cheap cascade and the rule-12
last-resort bench. It does **not** deepen the sensitive bench: all
264 are paid OpenRouter routes, spillway-sensitive-excluded, so
sensitive turns still ride private-free → deepinfra (cleared) →
premium → excluded last resort. OpenRouter free routes share one
pool (1,000 req/day, 20 RPM) and none were added. Quality scores
on the 264 are seeds, not measurements; the tooling/long-context
batteries are the owed measurement pass.

## Remainders owed

- **Live-502 vs git-seed-170 registry reconciliation** — still
  owed, deliberately not forced tonight. Live file is state, repo
  copy is seed; tonight's enablement lives only in the live file
  (and this record). Test premises continue to pin the seed.
- 3 baseline OpenRouter paid entries with `public_data_only: true`
  (unreachable for internal clients) — fix or retire deliberately.
- GHCR provenance swap for v0.15.2 (`sha-81a2e58`) — carried from
  the zero-eligible exec doc.
- OpenClaw upstream_400 spillway failures — still undiagnosed.
- Battery measurement for the 264 seed quality scores.

Working files: `~/workspace/sr-or-enablement-20261216/`
(categorize.py, probe.py, probe results, build_registry.py,
enablement-summary.json, smoke-verify.py + outputs).
