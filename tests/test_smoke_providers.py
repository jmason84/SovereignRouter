"""Structured smoke tests for the 2026-11-11/12 provider expansion.

The registry grew from 15 to 22 models (21 enabled) across two days:
cerebras + novita + zai/glm-4.7-flash (2026-11-12), then five staged
entries enabled the same day (google, cloudflare x2, mistral x2 —
mistral reclassified to the PAID lane after its free tier proved to
issue no API keys), meta/muse-spark-1.1 enabled once billing cleared,
and huggingface/gpt-oss-120b-cerebras DELETED (the HF passthrough
ignored every reasoning control; Cerebras is called direct only).

These tests pin the *shape and intent* of that state so a future
registry edit that silently changes a lane, a price, a flag or a
client's lane list fails loudly here:

  * every entry: required fields present and well-typed, lane valid,
    prices sane for its lane class;
  * the Nov 11-12 additions carry exactly the lanes / flags / limits /
    prices they were deployed with;
  * exactly one disabled entry (the deliberate siliconflow duplicate);
  * client lane lists match the 2026-11-12 intent — hermes/n8n gained
    public-only-free, openclaw keeps premium, crm has NO public access;
  * selection-level: a sensitive turn never selects a public-only-free
    or sensitive-excluded entry (even when pinned by name), a public
    turn CAN select public-only-free entries, and a pin for each new
    entry serves that entry when eligible.

No network: HTTP-level tests run against a recording MockTransport,
mirroring tests/test_fixpass.py's build_recording_app. The production
clients.json lives only on VM103, so the client-policy tests build
the file from the stated intent (the same way conftest.py builds its
fixture clients) and load it through the real loader.

Later the same day (2026-11-12) the free-catalog expansion added 20
more routes (registry 42 entries, 36 enabled) on the owner's order:
15 public-only-free, openrouter/free-router in private-free (its
data_collection=deny probe passed ONLY without the reasoning-disable
— the endpoint mandates reasoning), and 5 shipped DISABLED with dated
probe-failure notes in the registry: google/gemma-4-31b-it (Google
500 INTERNAL on every probe shape), cloudflare/glm-5.3-flash (not
available on the Workers Free plan — structural), inkling (403,
gated to "agentic harnesses"), and both OpenRouter gemma routes
(upstream 429 rate-limit wall on every probe round). Four Cloudflare
routes ship enabled although their deploy probes were blocked by the
shared neuron pool being exhausted for the day — an explained,
pool-level failure that hit the pre-existing Cloudflare entries
identically; their notes say so.

Expansion phase 2 (later 2026-11-12, owner's order — more options
with verified prices) added 39 more routes (registry 81 entries, 72
enabled): paid breadth across OpenRouter, SiliconFlow, DeepInfra,
Novita, Hugging Face (:deepinfra backends only), Mistral, Z.ai and
Meta, plus Cerebras' second model on the trial pool, Aion's two
free-allowance routes, two NVIDIA routes (each carrying the
trial-terms caveat verbatim in its notes) and Google's gemini-3.1
flash-lite. Every paid price traces to the provider's own published
source. Three phase-2 routes shipped DISABLED with dated notes:
openrouter/kimi-k2.6 (plain probe returned empty content — reasoning
burn), meta/muse-spark-1.3 (no content even at 2048 tokens) and
google/gemma-4-26b-it (intermittent Google 500s). The same change
corrected SiliconFlow's two existing price seeds to SF's own
published list (the OpenRouter-endpoint seeds were half of SF's own
GLM-5.3 price) and lowered openrouter/north-mini-code-free's chat /
long-context quality on Article Engine failure evidence (16
malformed-JSON drafts reconciled 1:1 to it) — drafting-class shadow
selection must now exclude it while L1 simple chat still reaches it.

The consolidated free-model update (2026-11-15, owner's order;
registry 88 entries, 72 enabled) added seven routes DISABLED —
openrouter/ling-3.2-flash-free, openrouter/particle-1-free and five
unorouter routes, all public-only-free, staged for the owner's
enable ruling — and disabled openrouter/lfm-2.5-2.6b-free, whose
upstream model id was deleted. The premise tables below carry the
cohort as NOV15_DISABLED_IDS; the registry commit landed without
updating them and CI went red on main until the 2026-11-15 fix
restored the premises (the update itself had been validated with
the invariant battery only).

v0.9.1 (2026-11-15, owner's full-fix-set ruling): F-16 set
spillway_sensitive_excluded on openrouter/dots-3-note-preview-free
and openrouter/north-mini-code-free (they sat inside the sensitive
wall via private-free while seven OpenRouter siblings were
excluded; SENSITIVE_EXCLUDED_IDS below grows by those two), and
F-17 disabled BOTH aion entries (20k tokens/day account cap is
smaller than one ordinary fleet request; V091_DISABLED_IDS below;
their tooling-battery scores stay on the disabled entries). Enabled
count 72 -> 70.

The nRouter build-in (2026-11-17, owner's order; registry 98
entries, 70 enabled) added ten routes DISABLED — nrouter/gpt-5-nano,
gpt-5-mini, gpt-4.1-mini, gpt-5.4-mini, mistral-small-2503,
qwen3-32b, qwen3-coder-480b-a35b, deepseek-v4.1-flash,
amazon-nova-lite-v1 and llama-3.3-70b-instruct, all paid lane,
probe-proven (chat + tool call each) and staged for the owner's
enable ruling. nRouter is an aggregator (CloudAct; zero-retention /
no-training terms, but traffic passes to upstream clouds), so all
ten ship flagged spillway_sensitive_excluded provider-wide;
NROUTER_DISABLED_IDS below carries the cohort and
SENSITIVE_EXCLUDED_IDS grows by the ten. As with the 2026-11-15
update, the registry commit landed without updating these premises
and CI went red on main until the same-day fix restored them.

The ready-groups enable (2026-11-17, owner's ruling; registry 98
entries, 87 enabled) enabled all seventeen staged routes in one
pass: the ten nRouter routes, the five UnoRouter routes and the
two OpenRouter adds (ling-3.2-flash-free, particle-1-free).
NROUTER_DISABLED_IDS below is emptied (the cohort is live; the
constant stays so the disabled-set union keeps its shape) and
NOV15_DISABLED_IDS shrinks to openrouter/lfm-2.5-2.6b-free, the
one 2026-11-15 change that was a disable rather than a staged add.
The nRouter ten remain spillway_sensitive_excluded — enabling a
route does not clear its provider for sensitive spillway. This
time the premises moved in the same pass as the registry, per the
2026-11-15/17 lesson.

Same-day correction (2026-11-17): two of the seventeen failed
their live pin-smokes twice, spaced — unorouter/qwen3.5-397b-a17b
(upstream 403, then 429 with an empty length_no_content
completion) and unorouter/claude-haiku-4-5-20251001 (upstream 503
on both attempts) — and were RE-DISABLED the same day, per the
standing rule that a route which cannot serve does not stay
enabled. Enabled count 87 -> 85; both ids return to
NOV15_DISABLED_IDS below, and each registry note carries the
dated evidence. The other fifteen serves landed on-pin at 200
(ling-3.2-flash-free on a spaced retry, after a shared-pool 429).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import SRC, _sha, auth, chat_body, registry_variant
from clients import load_clients
from gateway import GatewayConfig, create_app
from registry import LANES, TASK_CLASSES, load_registry

RAW = json.loads((SRC / "registry.json").read_text())
REG = load_registry(SRC / "registry.json")
BY_ID = {e.id: e for e in REG.entries}
RAW_BY_ID = {m["id"]: m for m in RAW["models"]}

# basic_auth_url detector payload (same marker as test_paid_spillway).
SENSITIVE_TEXT = (
    "restart the nginx container, then check the deploy endpoint "
    "https://deploy:s3cr3tpass@192.168.0.166:8443/status and report back"
)
L4 = {"X-Sovereign-Level": "4"}

PUBLIC_FREE_IDS = ("zai/glm-4.7-flash", "google/gemini-3.5-flash-lite",
                   "cloudflare/gpt-oss-120b", "cloudflare/glm-4.7-flash",
                   # free-catalog expansion 2026-11-12 (enabled subset)
                   "zai/glm-4.5-flash", "zai/glm-4.6v-flash",
                   "cloudflare/llama-4-scout", "cloudflare/qwen3.8-27b",
                   "cloudflare/gpt-oss-20b", "cloudflare/mistral-small-3.1",
                   "openrouter/nemotron-3.5-lightning-free",
                   "openrouter/nemotron-3-nano-omni-free",
                   "openrouter/ernie-5.5-flash-free",
                   "openrouter/flint-free",
                   "openrouter/lfm-3-1.7b-free",
                   "openrouter/lfm-2.5-2.6b-free",
                   "openrouter/nemotron-3-ultra-free",
                   "openrouter/nemotron-3.5-super-vl-free",
                   # expansion phase 2 (2026-11-12, enabled subset)
                   "google/gemini-3.1-flash-lite",
                   "aion/aion-3.5-mini", "aion/aion-2.0",
                   "nvidia/nemotron-3.5-lightning",
                   "nvidia/nemotron-3-nano-omni",
                   # consolidated free-model update 2026-11-15 — all
                   # seven added DISABLED (staged for the owner's
                   # enable ruling); they are public-lane entries, so
                   # they belong in this list. ENABLED 2026-11-17 by
                   # the owner's ready-groups ruling — the shadow
                   # tests below now expect the lane/quality
                   # treatment for them, not the "disabled" skip
                   # (two UnoRouter routes were re-disabled the
                   # same day on failed pin-smokes; the shadow
                   # tests branch on each entry's live enabled flag,
                   # so they read correctly either way).
                   "openrouter/ling-3.2-flash-free",
                   "openrouter/particle-1-free",
                   "unorouter/claude-haiku-4-5-20251001",
                   "unorouter/codestral-latest",
                   "unorouter/gemini-3.5-flash-lite",
                   "unorouter/mistral-small-3.2",
                   "unorouter/qwen3.5-397b-a17b")
# The five expansion routes that shipped DISABLED, each with a dated
# probe-failure note in the registry (see module docstring).
FREE20_DISABLED_IDS = ("google/gemma-4-31b-it", "cloudflare/glm-5.3-flash",
                       "openrouter/inkling-2-small-free",
                       "openrouter/gemma-4-31b-free",
                       "openrouter/gemma-4-26b-free")
# The phase-2 routes that shipped DISABLED and remain disabled, each
# with a dated probe-failure note (reasoning-burn empty content,
# intermittent Google 500s — see PHASE2_ENTRIES). meta/muse-spark-1.3
# also shipped disabled but was RE-ENABLED 2026-11-12 by the owner's
# deploy decision at the v0.6.1 minimal-effort profile (its no-content
# behavior was a default-effort artifact — see its registry note), so
# it is no longer in this set.
EXPAND2_DISABLED_IDS = ("openrouter/kimi-k2.6",
                        "google/gemma-4-26b-it")
# The 2026-11-15 consolidated free-model update: seven routes added
# DISABLED (staged for the owner's enable ruling), plus
# openrouter/lfm-2.5-2.6b-free, disabled the same day because its
# upstream model id was deleted (registry note carries the evidence).
# 2026-11-17 (owner's ready-groups ruling): the seven staged adds
# were ENABLED — but two UnoRouter routes failed their live
# pin-smokes twice the same day (qwen3.5-397b: upstream 403 then
# 429/empty completion; claude-haiku-4-5: upstream 503 twice) and
# were RE-DISABLED on that evidence, so they rejoin this cohort
# alongside the lfm disable.
NOV15_DISABLED_IDS = ("openrouter/lfm-2.5-2.6b-free",
                      "unorouter/claude-haiku-4-5-20251001",
                      "unorouter/qwen3.5-397b-a17b")
# v0.9.1 (F-17, owner's ruling 2026-11-15): both Aion entries
# disabled — the account-wide 20,000 tokens/day free allowance is
# smaller than one ordinary fleet request, so the rung could only
# serve small requests; each entry's registry note carries the
# dated reason and its tooling-battery score is preserved.
V091_DISABLED_IDS = ("aion/aion-3.5-mini", "aion/aion-2.0")
# The 2026-11-17 nRouter build-in: ten routes added DISABLED
# (probe-proven, paid lane, staged for the owner's enable ruling).
# 2026-11-17 (owner's ready-groups ruling, same day): all ten were
# ENABLED — the cohort is empty now; the constant stays so the
# disabled-set union below keeps its shape. The ten remain in
# SENSITIVE_EXCLUDED_IDS: enabling does not clear the aggregator
# for sensitive spillway.
NROUTER_DISABLED_IDS = ()
# 2026-11-27 (v0.10.2, owner's order): the two OpenRouter free routes
# whose upstreams were proven DELETED by their captured error bodies
# ("no longer available on OpenRouter: no provider serves this model
# anymore") — 713 wasted attempts in the prior 72h. Disabled, not
# deleted: the entries and their notes stay as the record.
V0102_DISABLED_IDS = ("openrouter/north-mini-code-free",
                      "openrouter/dots-3-note-preview-free")
# 2026-11-27 (v0.10.3, cleanup loop): five more lanes disabled on
# error-body proof — the three Meta muse-spark entries (402
# billing_not_configured, account_dead), ollama/gpt-oss-120b (402)
# and novita/gpt-oss-120b (403 ACCESS_DENY). Each burned cascade
# attempts daily; each entry's note records the evidence.
V0103_DISABLED_IDS = ("meta/muse-spark-1.1", "meta/muse-spark-1.2",
                      "meta/muse-spark-1.3", "ollama/gpt-oss-120b",
                      "novita/gpt-oss-120b")
# v0.10.7 model import (Jordan's order 2026-11-27 23:06 MST): every
# imported route ships disabled (PENDING-PROBE / PENDING-KEY).
V0107_IMPORT_DISABLED_IDS = (
    "deepinfra/qwen3-coder-480b-turbo", "deepinfra/qwen3-coder-30b",
    "deepinfra/deepseek-v4.1-flash", "deepinfra/nemotron-3-ultra",
    "deepinfra/kimi-k2.6", "huggingface/qwen3-coder-480b",
    "nvidia/nemotron-3-ultra", "nvidia/kimi-k3.1-pro",
    "orcarouter/deepseek-v4.1-flash-free", "orcarouter/glm-5.3-flash-free",
    "kilo/auto-free", "kilo/beam-free",
)
# v0.10.8 (ROUTER-KEYS-20261127, Jordan's go 2026-11-27 23:39 MST): keys
# installed on VM103; one more OrcaRouter free route added, disabled.
V0108_DISABLED_IDS = ("orcarouter/deepseek-v4-flash-free",)
# 2026-12-01 (registry fix list, owner's order): eight more entries
# disabled on proof — novita/llama-3.1-8b (403 ACCESS_DENY, 23 attempts
# 0 served), novita/glm-4.7-flash (404 MODEL_NOT_FOUND since
# 2026-11-13), novita/kimi-k2.5 (pinned probe 2026-12-01: 404
# MODEL_NOT_FOUND), openrouter/ling-3.2-flash-free (free slug retired
# upstream, 404s), and four nRouter routes whose registry name forms
# 404 as unknown-model upstream (their correct spellings are a future
# re-spell pass, deliberately not part of the fix list).
FIXLIST_20261201_DISABLED_IDS = (
    "novita/llama-3.1-8b", "novita/glm-4.7-flash", "novita/kimi-k2.5",
    "openrouter/ling-3.2-flash-free",
    "nrouter/amazon-nova-lite-v1", "nrouter/qwen3-32b",
    "nrouter/qwen3-coder-480b-a35b", "nrouter/llama-3.3-70b-instruct",
)
# 2026-12-09 (Tier-1 catalog import, owner's order): 53 Tier-1 rows
# added; 23 shipped DISABLED on probe evidence (each registry note is
# dated and states the class) — 14 UnoRouter routes consent-blocked
# (consent_required, never accepted on the owner's behalf), 5
# gemma-4-26b persona variants free-allowance saturated (429 on both
# probe rounds, inconclusive), 3 upstream-dead/saturated (503 on both
# rounds), 1 posture hold (kilo/glyph-cluster — probes passed; the
# Dec-1 data-posture exclusion is the owner's call). Plus the
# delisting disable: openrouter/flint-free's upstream slug
# (recursive/flint-v1.0:free) was re-verified ABSENT from the live
# OpenRouter catalog; flint-v1.1-free is its enabled successor.
TIER1_20261209_DISABLED_IDS = (
    "kilo/glyph-cluster",
    "unorouter/command-a-plus-05-2026", "unorouter/minimax-m2.7",
    "unorouter/solar-pro4",
    "unorouter/gemini-2.5-flash", "unorouter/gemini-2.5-flash-lite",
    "unorouter/gemini-3-flash", "unorouter/gemini-3.8-flash",
    "unorouter/gemma-4-26b", "unorouter/mistral-small",
    "unorouter/qwen2.5-coder-32b", "unorouter/qwen3-235b",
    "unorouter/llama-3.1-8b", "unorouter/llama-3.2-11b-vision",
    "unorouter/qwen2.5-vl-7b-instruct-awq",
    "unorouter/nemotron-sea-lion-v4.8-120b-a12b",
    "unorouter/qwen-sea-lion-v4-32b-it",
    "unorouter/qwen-sea-lion-v4.5-27b-it",
    "unorouter/gemma-4-26b-a4b-it-chimerax",
    "unorouter/gemma-4-26b-a4b-it-darksoul",
    "unorouter/gemma-4-26b-a4b-it-luminous",
    "unorouter/gemma-4-26b-a4b-it-meromero",
    "unorouter/gemma-4-26b-a4b-it-moonlight",
    "openrouter/flint-free",
)
# Every entry whose provider posture was reviewed and NOT cleared for
# sensitive traffic. The gateway drops these for sensitive turns in
# every pass, pins included (gateway v0.5.6+).
SENSITIVE_EXCLUDED_IDS = (
    "siliconflow/glm-5.3", "siliconflow/deepseek-v4-pro",
    "huggingface/deepseek-v4-flash", "cerebras/gpt-oss-120b",
    "novita/gpt-oss-120b", "mistral/mistral-large", "mistral/codestral",
    # expansion phase 2 (2026-11-12): the five third-party-host
    # providers are flagged provider-wide; the OpenRouter paid batch
    # and the new Z.ai paid entries are flagged per-entry on the
    # brief's conservative direction (deny probes passed, but no
    # auditable data-policy metadata exists for the aggregator).
    "cerebras/qwen-3.8-27b",
    "novita/llama-3.1-8b", "novita/glm-4.7-flash", "novita/qwen3.8-flash",
    "novita/deepseek-v4-flash-0731", "novita/qwen3.8-27b",
    "novita/kimi-k2.5", "novita/glm-4.6",
    "siliconflow/qwen3-32b", "siliconflow/deepseek-v3.2",
    "siliconflow/deepseek-v4-flash",
    "huggingface/glm-5.3-flash", "huggingface/qwen3.8-27b",
    "mistral/mistral-small", "mistral/ministral-8b", "mistral/mistral-medium",
    "openrouter/deepseek-v4-flash", "openrouter/glm-5.3-flash",
    "openrouter/qwen3.8-flash", "openrouter/gemini-3.1-flash-lite",
    "openrouter/llama-4-maverick", "openrouter/claude-haiku-5.5",
    "openrouter/kimi-k2.6",
    "zai/glm-4.6", "zai/glm-5.3-flash",
    # v0.9.1 (F-16): the two OpenRouter free routes that sat inside
    # the sensitive wall via private-free join their seven excluded
    # OpenRouter siblings (owner's ruling 2026-11-15).
    "openrouter/dots-3-note-preview-free",
    "openrouter/north-mini-code-free",
    # 2026-12-01 (registry fix list): the OpenRouter free meta-router
    # joins the flagged set — it rotates over unverifiable free
    # backends; both private-free siblings already carried the flag.
    "openrouter/free-router",
    # 2026-11-17: nRouter is an aggregator — all ten routes flagged
    # provider-wide at build-in (owner's order; terms are
    # zero-retention / no-training, but upstreams are third-party
    # clouds and no route is owner-cleared for sensitive traffic).
    "nrouter/gpt-5-nano", "nrouter/gpt-5-mini", "nrouter/gpt-4.1-mini",
    "nrouter/gpt-5.4-mini", "nrouter/mistral-small-2503",
    "nrouter/qwen3-32b", "nrouter/qwen3-coder-480b-a35b",
    "nrouter/deepseek-v4.1-flash", "nrouter/amazon-nova-lite-v1",
    "nrouter/llama-3.3-70b-instruct",
    # v0.10.7 (2026-11-27): the HF Qwen3-Coder import inherits the
    # provider-wide HF flag (shipped disabled).
    "huggingface/qwen3-coder-480b",
    # 2026-12-09 (Tier-1 import): the 21 new Mistral paid routes
    # inherit the provider-wide Mistral flag of their siblings
    # (posture reviewed at import; none owner-cleared).
    "mistral/codestral-2508", "mistral/magistral-medium-latest",
    "mistral/magistral-small-latest", "mistral/ministral-14b-2512",
    "mistral/ministral-14b-latest", "mistral/ministral-3b-2512",
    "mistral/ministral-3b-latest", "mistral/ministral-8b-2512",
    "mistral/mistral-code-fim-latest", "mistral/mistral-code-latest",
    "mistral/mistral-large-2512", "mistral/mistral-large-4",
    "mistral/mistral-large-4-0", "mistral/mistral-medium-2604",
    "mistral/mistral-medium-3", "mistral/mistral-medium-3-5",
    "mistral/mistral-medium-3.5", "mistral/mistral-small-2603",
    "mistral/mistral-vibe-cli-fast", "mistral/mistral-vibe-cli-latest",
    "mistral/mistral-vibe-cli-with-tools",
)
ALL_PROVIDER_KEYS = {p: "fake" for p in {e.provider for e in REG.entries}}


# ----------------------------------------------------------------------
# registry shape: every entry, parametrized
# ----------------------------------------------------------------------

@pytest.mark.parametrize("entry", REG.entries, ids=[e.id for e in REG.entries])
def test_entry_required_fields_well_typed(entry):
    assert isinstance(entry.id, str) and "/" in entry.id
    assert isinstance(entry.provider, str) and entry.provider
    assert isinstance(entry.model, str) and entry.model
    assert entry.lane in LANES
    assert isinstance(entry.context_tokens, int) and entry.context_tokens > 0
    assert isinstance(entry.enabled, bool)
    # prices: present (loader defaults 0.0), numeric, never negative
    for price in (entry.input_usd_per_million, entry.output_usd_per_million):
        assert isinstance(price, (int, float)) and price >= 0
    if entry.cached_input_usd_per_million is not None:
        assert entry.cached_input_usd_per_million >= 0
    # quality: only known task classes, scores in 1..5
    assert entry.quality
    assert set(entry.quality) <= set(TASK_CLASSES)
    assert all(isinstance(v, int) and 1 <= v <= 5
               for v in entry.quality.values())
    # an entry must resolve to a real https upstream: its own base_url
    # or the provider default in registry.PROVIDER_BASE_URLS
    assert entry.effective_base_url.startswith("https://")
    # limits: only the quota store's known windows, positive values
    assert set(entry.limits) <= {"rpm", "tpm", "rpd", "tpd"}
    assert all(isinstance(v, (int, float)) and v > 0
               for v in entry.limits.values())
    assert isinstance(entry.extra_body, dict)
    assert isinstance(entry.spillway_sensitive_excluded, bool)


@pytest.mark.parametrize("entry", REG.entries, ids=[e.id for e in REG.entries])
def test_entry_raw_json_required_keys(entry):
    raw = RAW_BY_ID[entry.id]
    for key in ("id", "provider", "model", "lane", "quality",
                "context_tokens", "input_usd_per_million",
                "output_usd_per_million"):
        assert key in raw, f"{entry.id}: raw entry missing {key!r}"


def test_registry_counts_and_unique_ids():
    assert len(REG.entries) == 170
    assert len(BY_ID) == 170  # ids unique (loader also enforces)
    # 2026-11-27 (v0.10.8): +1 orcarouter route, disabled. (v0.10.7 model import: +12 routes, all disabled;
    # the enabled count is unchanged.
    # 73 enabled at 81 entries; 2026-11-15 added 7 disabled routes
    # and disabled lfm-2.5-2.6b-free (upstream deleted): 88 - 16 = 72.
    # v0.9.1 (F-17) disabled both Aion entries: 88 - 18 = 70.
    # 2026-11-17 added 10 nRouter routes, all disabled: 98 - 28 = 70.
    # 2026-11-17 ready-groups enable (owner's ruling): the 10
    # nRouter + 5 UnoRouter + ling/particle routes enabled:
    # 98 - 11 = 87. Same-day correction: qwen3.5-397b and
    # claude-haiku-4-5 re-disabled on failed pin-smokes:
    # 98 - 13 = 85.
    # 2026-11-27 (v0.10.2): north-mini-code-free and
    # dots-3-note-preview-free disabled (upstreams deleted):
    # 98 - 15 = 83.
    # 2026-11-27 (v0.10.3): the five error-body-proven dead lanes
    # (meta x3, ollama, novita) disabled: 98 - 20 = 78.
    # 2026-12-01 (registry fix list): eight more dead entries
    # disabled (see FIXLIST_20261201_DISABLED_IDS): 111 - 41 = 70.
    # 2026-12-09 (Tier-1 import + keeper sync): +59 entries (53
    # Tier-1 adds + 6 keeper adds); 24 of the adds shipped disabled
    # and flint-free was disabled on its upstream delisting (see
    # TIER1_20261209_DISABLED_IDS): 170 - 65 = 105.
    assert sum(1 for e in REG.entries if e.enabled) == 105


def test_registry_get_by_id_is_exact_for_every_entry():
    # Registry.get() matches id OR upstream model string, first hit
    # wins — so an entry whose id equals another entry's model string
    # must sit EARLIER in the file. Phase 2 created exactly one such
    # pair (google/gemini-3.1-flash-lite vs the OpenRouter entry whose
    # upstream model string is "google/gemini-3.1-flash-lite"); if a
    # future edit reorders them, pins for the Google entry silently
    # serve the OpenRouter one. Guard the whole registry, not the
    # pair.
    for e in REG.entries:
        assert REG.get(e.id) is not None and REG.get(e.id).id == e.id


def test_disabled_entries_are_exactly_the_known_set():
    disabled = {e.id for e in REG.entries if not e.enabled}
    # the deliberate siliconflow duplicate + the five free-expansion
    # routes whose deploy probes failed + the phase-2 routes whose
    # probes failed and remain disabled (each registry note is dated
    # 2026-11-12 and states the failure; none may silently re-enable —
    # muse-spark-1.3 left this set only via the owner's explicit
    # 2026-11-12 re-enable decision, recorded in its registry note)
    assert disabled == {"siliconflow/deepseek-v4-pro"} | \
        set(FREE20_DISABLED_IDS) | set(EXPAND2_DISABLED_IDS) | \
        set(NOV15_DISABLED_IDS) | set(V091_DISABLED_IDS) | \
        set(NROUTER_DISABLED_IDS) | set(V0102_DISABLED_IDS) | \
        set(V0103_DISABLED_IDS) | set(V0107_IMPORT_DISABLED_IDS) | \
        set(V0108_DISABLED_IDS) | set(FIXLIST_20261201_DISABLED_IDS) | \
        set(TIER1_20261209_DISABLED_IDS)
    # the siliconflow entry is a duplicate ROUTE, not a distinct
    # model: DeepSeek V4 Pro is still reachable via the direct entry
    assert BY_ID["siliconflow/deepseek-v4-pro"].model == \
        "deepseek-ai/DeepSeek-V4-Pro"
    assert BY_ID["deepseek/deepseek-v4-pro"].enabled is True
    for entry_id in FREE20_DISABLED_IDS + EXPAND2_DISABLED_IDS:
        assert "DISABLED AT DEPLOY" in BY_ID[entry_id].notes


def test_deleted_hf_cerebras_route_stays_deleted():
    # Deleted 2026-11-12 on the owner's order (HF passthrough fault,
    # 2026-11-11). Cerebras is called DIRECT only — the direct entry
    # below is the replacement, and no entry may route gpt-oss-120b
    # through Hugging Face again.
    assert "huggingface/gpt-oss-120b-cerebras" not in BY_ID
    assert all(":cerebras" not in e.model for e in REG.entries)
    assert all("cerebras" not in e.id or e.provider == "cerebras"
               for e in REG.entries)
    assert BY_ID["cerebras/gpt-oss-120b"].enabled is True


def test_sensitive_excluded_set_is_exactly_the_reviewed_providers():
    flagged = {e.id for e in REG.entries if e.spillway_sensitive_excluded}
    assert flagged == set(SENSITIVE_EXCLUDED_IDS)
    # no provider is owner-cleared for sensitive traffic yet (Decision:
    # sensitive turns stay in private lanes / the spillway ruling)
    assert all(not e.sensitive_cleared for e in REG.entries)


# ----------------------------------------------------------------------
# pricing posture per lane class
# ----------------------------------------------------------------------

@pytest.mark.parametrize("entry", REG.entries, ids=[e.id for e in REG.entries])
def test_prices_match_lane_posture(entry):
    if entry.lane == "public-only-free":
        # the lane exists to spend $0 allocations / free tiers
        assert entry.input_usd_per_million == 0
        assert entry.output_usd_per_million == 0
        assert entry.cached_input_usd_per_million in (None, 0)
    elif entry.lane in ("paid", "premium") and entry.enabled:
        # an enabled paid entry at $0 would corrupt spend accounting
        # and cost-order selection alike
        assert entry.input_usd_per_million > 0
        assert entry.output_usd_per_million > 0
    else:
        # private-free: the lane marks DATA POSTURE, not price — Groq
        # carries real Developer-plan prices for accounting (owner
        # decision 2026-11-09), OpenRouter's free routes are $0.
        assert entry.input_usd_per_million >= 0
        assert entry.output_usd_per_million >= 0


# ----------------------------------------------------------------------
# the Nov 11-12 additions, one by one
# ----------------------------------------------------------------------

# id -> (lane, (in, out) $/1M, context_tokens)
NEW_ENTRIES = {
    "cerebras/gpt-oss-120b": ("paid", (0.35, 0.75), 65536),
    "novita/gpt-oss-120b": ("paid", (0.05, 0.25), 131072),
    "zai/glm-4.7-flash": ("public-only-free", (0.0, 0.0), 200000),
    "google/gemini-3.5-flash-lite": ("public-only-free", (0.0, 0.0), 1048576),
    "cloudflare/gpt-oss-120b": ("public-only-free", (0.0, 0.0), 131072),
    "cloudflare/glm-4.7-flash": ("public-only-free", (0.0, 0.0), 131072),
    "mistral/mistral-large": ("paid", (2.00, 6.00), 262144),
    "mistral/codestral": ("paid", (0.30, 0.90), 262144),
    "meta/muse-spark-1.1": ("premium", (1.25, 4.25), 262144),
}


@pytest.mark.parametrize("entry_id", sorted(NEW_ENTRIES))
def test_new_entry_lane_prices_context(entry_id):
    lane, prices, context = NEW_ENTRIES[entry_id]
    e = BY_ID[entry_id]
    if entry_id in V0103_DISABLED_IDS:
        # v0.10.3: disabled on error-body proof (see
        # V0103_DISABLED_IDS); lane/prices/context remain the record.
        assert e.enabled is False
    else:
        assert e.enabled is True
    assert e.lane == lane
    assert (e.input_usd_per_million, e.output_usd_per_million) == prices
    assert e.context_tokens == context


def test_cerebras_direct_trial_shape():
    e = BY_ID["cerebras/gpt-oss-120b"]
    # direct provider URL (the deleted route was the HF passthrough)
    assert e.effective_base_url == "https://api.cerebras.ai/v1"
    assert e.model == "gpt-oss-120b"
    # reasoning damped, never off: effort pinned low via extra_body
    assert e.extra_body == {"reasoning_effort": "low"}
    # trial-tier limits, exactly as deployed
    assert e.limits == {"rpm": 5, "tpm": 90000, "tpd": 1000000}
    assert e.spillway_sensitive_excluded is True


def test_novita_cheapest_120b_route():
    e = BY_ID["novita/gpt-oss-120b"]
    assert e.effective_base_url == "https://api.novita.ai/v3/openai"
    assert e.model == "openai/gpt-oss-120b"
    assert e.spillway_sensitive_excluded is True


def test_public_only_free_additions_are_zero_priced_and_flagged_by_lane():
    for entry_id in PUBLIC_FREE_IDS:
        e = BY_ID[entry_id]
        assert e.lane == "public-only-free"
        # public-only-free entries are kept out of sensitive selection
        # by their LANE (gateway: sensitive_public_lane), not the flag
        assert e.spillway_sensitive_excluded is False
    assert BY_ID["google/gemini-3.5-flash-lite"].limits == \
        {"rpm": 10, "rpd": 1000}
    assert BY_ID["google/gemini-3.5-flash-lite"].quality_for("long-context") == 5
    assert BY_ID["cloudflare/gpt-oss-120b"].model == "@cf/openai/gpt-oss-120b"
    assert BY_ID["cloudflare/glm-4.7-flash"].model == "@cf/zai-org/glm-4.7-flash"
    assert BY_ID["zai/glm-4.7-flash"].model == "glm-4.7-flash"


def test_mistral_is_paid_and_sensitive_excluded():
    # Deployed staged as "free"; the premise died at the console (the
    # Free plan issues no API keys) and the owner funded $10 PAYG —
    # both entries are PAID at published rates, still excluded from
    # sensitive traffic on the third-party-hosting rule.
    for entry_id in ("mistral/mistral-large", "mistral/codestral"):
        e = BY_ID[entry_id]
        assert e.lane == "paid"
        assert e.spillway_sensitive_excluded is True
        assert e.limits == {"rpm": 60, "tpm": 500000}
        assert e.effective_base_url == "https://api.mistral.ai/v1"
    assert BY_ID["mistral/codestral"].quality_for("code") == 5


def test_meta_muse_spark_enabled_in_premium():
    # Renamed premise, kept name: the entry's premium shape is still
    # pinned below, but v0.10.3 (2026-11-27) DISABLED it — Meta's
    # account died again (402 billing_not_configured on every call,
    # error_body-proven in the cleanup loop).
    e = BY_ID["meta/muse-spark-1.1"]
    assert e.lane == "premium" and e.enabled is False
    assert e.cached_input_usd_per_million == pytest.approx(0.15)
    assert e.effective_base_url == "https://api.meta.ai/v1"
    assert e.quality_for("chat") == 5 and e.quality_for("reasoning") == 5
    # NOTE: unlike mistral/cerebras/novita, this entry carries NO
    # spillway_sensitive_excluded flag (gateway + registry treat the
    # premium lane as the sensitive spillway's last resort, and
    # test_registry.py pins the flag set provider-wise without meta).
    assert e.spillway_sensitive_excluded is False


# ----------------------------------------------------------------------
# the free-catalog expansion (2026-11-12, +20 routes)
# ----------------------------------------------------------------------

# id -> (lane, enabled, context_tokens); all are $0 in/out by design
FREE20_ENTRIES = {
    "google/gemma-4-31b-it": ("public-only-free", False, 262144),
    "zai/glm-4.5-flash": ("public-only-free", True, 200000),
    "zai/glm-4.6v-flash": ("public-only-free", True, 200000),
    "cloudflare/llama-4-scout": ("public-only-free", True, 131072),
    "cloudflare/qwen3.8-27b": ("public-only-free", True, 262144),
    "cloudflare/glm-5.3-flash": ("public-only-free", False, 1048576),
    "cloudflare/gpt-oss-20b": ("public-only-free", True, 131072),
    "cloudflare/mistral-small-3.1": ("public-only-free", True, 131072),
    "openrouter/nemotron-3.5-lightning-free": ("public-only-free", True, 1000000),
    "openrouter/nemotron-3-nano-omni-free": ("public-only-free", True, 256000),
    "openrouter/inkling-2-small-free": ("public-only-free", False, 1048576),
    "openrouter/ernie-5.5-flash-free": ("public-only-free", True, 1024000),
    # disabled 2026-12-09: upstream slug delisted (see
    # TIER1_20261209_DISABLED_IDS); flint-v1.1-free succeeds it
    "openrouter/flint-free": ("public-only-free", False, 262144),
    "openrouter/lfm-3-1.7b-free": ("public-only-free", True, 262144),
    # disabled 2026-11-15: the upstream model id was deleted
    "openrouter/lfm-2.5-2.6b-free": ("public-only-free", False, 65536),
    "openrouter/nemotron-3-ultra-free": ("public-only-free", True, 1000000),
    "openrouter/gemma-4-31b-free": ("public-only-free", False, 262144),
    "openrouter/gemma-4-26b-free": ("public-only-free", False, 262144),
    "openrouter/nemotron-3.5-super-vl-free": ("public-only-free", True, 1000000),
    "openrouter/free-router": ("private-free", True, 200000),
}


@pytest.mark.parametrize("entry_id", sorted(FREE20_ENTRIES))
def test_free20_entry_lane_enabled_context(entry_id):
    lane, enabled, context = FREE20_ENTRIES[entry_id]
    e = BY_ID[entry_id]
    assert e.lane == lane
    assert e.enabled is enabled
    assert e.context_tokens == context
    # the whole batch exists to spend $0 allocations: zero prices,
    # and the shared-pool / posture story must stay in the notes
    assert e.input_usd_per_million == 0
    assert e.output_usd_per_million == 0
    assert "free-catalog expansion" in e.notes


def test_free20_openrouter_limits_seed_shared_pool_rpd():
    # v0.7.0: the shared-pool shape gained the pool's 20 RPM ceiling
    # alongside the 1,000 RPD — both are account-pool facts (NEW-01),
    # so every :free pool member carries both, identically.
    for entry_id, (_lane, _en, _ctx) in FREE20_ENTRIES.items():
        if entry_id.startswith("openrouter/"):
            assert BY_ID[entry_id].limits == {"rpd": 1000, "rpm": 20}, entry_id


def test_free_router_is_private_with_deny_only_extra_body():
    # The §5.2 conditional resolved POSITIVE for exactly one route,
    # and only in this shape: data_collection=deny WITHOUT the
    # reasoning-disable (the endpoint 400s "Reasoning is mandatory"
    # when reasoning.enabled=false is sent). Do not "fix" this to
    # match the other OpenRouter entries — it is probe-verified.
    e = BY_ID["openrouter/free-router"]
    assert e.lane == "private-free"
    assert e.extra_body == {"provider": {"data_collection": "deny"}}
    assert e.model == "openrouter/free"


def test_free20_conditionals_that_failed_deny_stay_public():
    # nemotron ultra + super-vl answered plain probes but their deny
    # probes 404'd ("No endpoints found matching your data policy"):
    # they must carry NO deny extra_body and sit in public-only-free.
    for entry_id in ("openrouter/nemotron-3-ultra-free",
                     "openrouter/nemotron-3.5-super-vl-free"):
        e = BY_ID[entry_id]
        assert e.lane == "public-only-free"
        assert e.extra_body == {}


def test_free20_tiny_models_are_seeded_at_the_floor():
    # the LFM minis exist for classification/extraction grunt work;
    # if their quality ever creeps up they would start winning task
    # classes they cannot actually serve
    assert BY_ID["openrouter/lfm-3-1.7b-free"].quality_for("chat") == 1
    assert BY_ID["openrouter/lfm-3-1.7b-free"].quality_for("reasoning") == 1
    assert BY_ID["openrouter/lfm-2.5-2.6b-free"].quality_for("chat") <= 2


# ----------------------------------------------------------------------
# expansion phase 2 (2026-11-12, +39 routes; prices provider-verified)
# ----------------------------------------------------------------------

# id -> (lane, enabled, context_tokens, (in, out) $/1M)
PHASE2_ENTRIES = {
    "openrouter/deepseek-v4-flash": ("paid", True, 1048576, (0.09, 0.18)),
    "openrouter/glm-5.3-flash": ("paid", True, 1048576, (0.15, 0.50)),
    "openrouter/qwen3.8-flash": ("paid", True, 1000000, (0.15, 0.47)),
    "openrouter/gemini-3.1-flash-lite": ("paid", True, 1048576, (0.25, 1.50)),
    "openrouter/llama-4-maverick": ("paid", True, 524288, (0.35, 1.00)),
    "openrouter/claude-haiku-5.5": ("paid", True, 1000000, (0.10, 0.50)),
    "openrouter/kimi-k2.6": ("paid", False, 262144, (0.65, 3.41)),
    "siliconflow/qwen3-32b": ("paid", True, 131072, (0.14, 0.57)),
    "siliconflow/deepseek-v3.2": ("paid", True, 163840, (0.27, 0.42)),
    "siliconflow/deepseek-v4-flash": ("paid", True, 1048576, (0.13, 0.28)),
    "deepinfra/gpt-oss-120b": ("paid", True, 131072, (0.037, 0.17)),
    "deepinfra/deepseek-v4-flash-0731": ("paid", True, 1048576, (0.06, 0.18)),
    "deepinfra/llama-3.1-8b-turbo": ("paid", True, 131072, (0.02, 0.04)),
    "deepinfra/mistral-small-24b": ("paid", True, 32768, (0.05, 0.08)),
    "deepinfra/qwen3.8-27b": ("paid", True, 262144, (0.20, 2.50)),
    "novita/llama-3.1-8b": ("paid", False, 16384, (0.02, 0.05)),  # 2026-12-01 fix list: disabled (403 ACCESS_DENY)
    "novita/glm-4.7-flash": ("paid", False, 200000, (0.07, 0.40)),  # 2026-12-01 fix list: disabled (404 MODEL_NOT_FOUND)
    "novita/qwen3.8-flash": ("paid", True, 1000000, (0.15, 0.47)),
    "novita/deepseek-v4-flash-0731": ("paid", True, 1048576, (0.44, 1.32)),
    "novita/qwen3.8-27b": ("paid", True, 1000000, (0.42, 3.00)),
    "novita/kimi-k2.5": ("paid", False, 262144, (0.60, 3.00)),  # 2026-12-01 fix list: disabled (probe 404 MODEL_NOT_FOUND)
    "novita/glm-4.6": ("paid", True, 204800, (0.55, 2.20)),
    "huggingface/glm-5.3-flash": ("paid", True, 1048576, (0.15, 0.50)),
    "huggingface/qwen3.8-27b": ("paid", True, 262144, (0.20, 2.50)),
    "mistral/mistral-small": ("paid", True, 262144, (0.15, 0.60)),
    "mistral/ministral-8b": ("paid", True, 262144, (0.15, 0.15)),
    "mistral/mistral-medium": ("paid", True, 262144, (1.50, 7.50)),
    "groq/qwen3.6-27b": ("private-free", True, 92000, (0.60, 3.00)),  # 2026-11-28: context corrected 131072 -> 92000 (gateway-estimate space) by the Groq cap bisect — Groq's window is 131,072 in Qwen tokens, which the o200k-based estimator over-admits (context_source groq-cap-probe:2026-11-28)
    "zai/glm-4.6": ("paid", True, 204800, (0.60, 2.20)),
    "zai/glm-5.3-flash": ("paid", True, 1048576, (0.15, 0.50)),
    "meta/muse-spark-1.2": ("premium", False, 1048576, (1.25, 4.25)),  # v0.10.3: disabled (402 billing_not_configured)
    "meta/muse-spark-1.3": ("premium", False, 1048576, (1.25, 4.25)),  # v0.10.3: disabled (402 billing_not_configured)
    "cerebras/qwen-3.8-27b": ("paid", True, 65536, (0.99, 1.49)),
    "aion/aion-3.5-mini": ("public-only-free", False, 262144, (0.0, 0.0)),  # v0.9.1 F-17: disabled
    "aion/aion-2.0": ("public-only-free", False, 131072, (0.0, 0.0)),  # v0.9.1 F-17: disabled
    "nvidia/nemotron-3.5-lightning": ("public-only-free", True, 262144,
                                      (0.0, 0.0)),
    "nvidia/nemotron-3-nano-omni": ("public-only-free", True, 256000,
                                     (0.0, 0.0)),
    "google/gemini-3.1-flash-lite": ("public-only-free", True, 1048576,
                                     (0.0, 0.0)),
    "google/gemma-4-26b-it": ("public-only-free", False, 262144, (0.0, 0.0)),
}


@pytest.mark.parametrize("entry_id", sorted(PHASE2_ENTRIES))
def test_phase2_entry_lane_enabled_context_prices(entry_id):
    lane, enabled, context, prices = PHASE2_ENTRIES[entry_id]
    e = BY_ID[entry_id]
    assert e.lane == lane
    assert e.enabled is enabled
    assert e.context_tokens == context
    assert (e.input_usd_per_million, e.output_usd_per_million) == prices
    assert "expansion phase 2" in e.notes


def test_phase2_siliconflow_price_corrections():
    # The 2026-11-07 SF seeds came from OpenRouter's endpoint listing
    # and understated SF's OWN published prices (GLM-5.3 by exactly
    # half). Phase 2 corrected both entries to SF's own list; if the
    # old numbers ever come back, spend accounting lies again.
    sf = BY_ID["siliconflow/glm-5.3"]
    assert (sf.input_usd_per_million, sf.output_usd_per_million) == \
        (1.40, 4.40)
    assert sf.cached_input_usd_per_million == pytest.approx(0.26)
    assert "PRICE CORRECTION" in sf.notes
    sfp = BY_ID["siliconflow/deepseek-v4-pro"]
    assert (sfp.input_usd_per_million, sfp.output_usd_per_million) == \
        (1.50, 3.135)
    assert "PRICE CORRECTION" in sfp.notes
    assert sfp.enabled is False  # correction only — still disabled


def test_phase2_cerebras_qwen_trial_shape():
    e = BY_ID["cerebras/qwen-3.8-27b"]
    # second model on the same dying trial pool as the gpt-oss entry:
    # same limits, same reasoning pin, direct URL only
    assert e.effective_base_url == "https://api.cerebras.ai/v1"
    assert e.extra_body == {"reasoning_effort": "low"}
    assert e.limits == {"rpm": 5, "tpm": 90000, "tpd": 1000000}
    assert e.spillway_sensitive_excluded is True


def test_phase2_aion_free_allowance_shape():
    for entry_id in ("aion/aion-3.5-mini", "aion/aion-2.0"):
        e = BY_ID[entry_id]
        assert e.lane == "public-only-free"
        assert e.effective_base_url == "https://api.aionlabs.ai/v1"
        # the free tier is ONE account-wide allowance (15 RPM /
        # 20k tokens/day), not per-model buckets
        assert e.limits == {"rpm": 15, "tpd": 20000}
    # reasoning shapes are probe-verified per model line: the 3.5
    # line cannot disable reasoning (low only), 2.0 accepts "none"
    assert BY_ID["aion/aion-3.5-mini"].extra_body == \
        {"reasoning_effort": "low"}
    assert BY_ID["aion/aion-2.0"].extra_body == \
        {"reasoning_effort": "none"}


def test_phase2_nvidia_entries_carry_trial_terms_caveat():
    # Hard requirement of the expansion order: every NVIDIA entry's
    # notes carry the trial-terms caveat substance verbatim — the
    # endpoint is evaluation-only per NVIDIA's own terms and was
    # added under the owner's order with that recorded.
    for entry_id in ("nvidia/nemotron-3.5-lightning",
                     "nvidia/nemotron-3-nano-omni"):
        e = BY_ID[entry_id]
        assert e.lane == "public-only-free"
        assert e.limits == {"rpm": 15}
        assert e.effective_base_url == \
            "https://integrate.api.nvidia.com/v1"
        assert "evaluation/testing use only per provider terms" in e.notes
        assert "~40 RPM account-wide cap" in e.notes
        assert "Jordan's expansion order with this caveat recorded" \
            in e.notes


def test_phase2_hf_backends_are_deepinfra_only():
    # standing rule: HF routes pin :deepinfra; a :cerebras HF route
    # must never reappear (see also the deletion guard above)
    for entry_id in ("huggingface/glm-5.3-flash",
                     "huggingface/qwen3.8-27b"):
        assert BY_ID[entry_id].model.endswith(":deepinfra")


def test_north_mini_code_quality_correction():
    # 2026-11-12 (owner's order, Article Engine evidence): drafting
    # classes lowered; code — its genuine strength — and infra /
    # reasoning untouched. The deny + reasoning-off extra_body that
    # keeps it private-free must NOT change.
    e = BY_ID["openrouter/north-mini-code-free"]
    assert e.quality_for("chat") == 2
    assert e.quality_for("long-context") == 2
    assert e.quality_for("code") == 4
    assert e.quality_for("infra") == 3
    assert e.quality_for("reasoning") == 3
    assert e.extra_body["provider"]["data_collection"] == "deny"
    assert e.extra_body["reasoning"]["enabled"] is False
    assert "QUALITY CORRECTION" in e.notes


def test_nemotron_ultra_free_leads_free_classes():
    # owner's routing philosophy (2026-11-12): among $0 routes, cost
    # ties, so quality decides — the free bench's strongest model
    # (550B, 1M ctx) carries the top free scores for chat/reasoning
    e = BY_ID["openrouter/nemotron-3-ultra-free"]
    assert e.quality_for("chat") == 5
    assert e.quality_for("reasoning") == 5
    assert e.quality_for("long-context") == 5
    free = [x for x in REG.entries
            if x.enabled and x.input_usd_per_million == 0
            and x.output_usd_per_million == 0]
    assert e.quality_for("chat") == max(x.quality_for("chat") for x in free)
    assert e.quality_for("reasoning") == \
        max(x.quality_for("reasoning") for x in free)


# ----------------------------------------------------------------------
# client policies (2026-11-12 lane intent)
# ----------------------------------------------------------------------

INTENT_CLIENTS = {
    "admin_key_sha256": _sha("admin-test-key"),
    "clients": [
        {"id": "hermes", "key_sha256": _sha("hermes-test-key"),
         "lanes": ["private-free", "paid", "public-only-free"],
         "premium_allowed": False, "daily_target_usd": 1.25},
        {"id": "openclaw", "key_sha256": _sha("openclaw-test-key"),
         "lanes": ["private-free", "paid", "premium", "public-only-free"],
         "premium_allowed": True, "daily_target_usd": 5.0,
         "premium_monthly_alert_usd": 20.0, "premium_daily_count_alert": 20},
        {"id": "n8n", "key_sha256": _sha("n8n-test-key"),
         "lanes": ["private-free", "paid", "public-only-free"],
         "premium_allowed": False, "daily_target_usd": 2.5},
        {"id": "crm", "key_sha256": _sha("crm-test-key"),
         "lanes": ["private-free", "paid"],
         "premium_allowed": False, "daily_target_usd": 1.25},
    ],
}


def _intent_store(tmp_path):
    p = tmp_path / "clients-intent.json"
    p.write_text(json.dumps(INTENT_CLIENTS))
    return load_clients(p)


def test_client_lanes_match_nov12_intent(tmp_path):
    store = _intent_store(tmp_path)
    assert store.get("hermes").lanes == \
        ("private-free", "paid", "public-only-free")
    assert store.get("n8n").lanes == \
        ("private-free", "paid", "public-only-free")
    assert store.get("openclaw").lanes == \
        ("private-free", "paid", "premium", "public-only-free")
    assert store.get("crm").lanes == ("private-free", "paid")
    assert store.get("hermes").premium_allowed is False
    assert store.get("n8n").premium_allowed is False
    assert store.get("crm").premium_allowed is False
    assert store.get("openclaw").premium_allowed is True


def test_crm_has_no_public_only_free_access(tmp_path):
    crm = _intent_store(tmp_path).get("crm")
    assert crm.lane_allowed("public-only-free") is False
    assert crm.lane_allowed("premium") is False
    assert crm.lane_allowed("private-free") is True
    assert crm.lane_allowed("paid") is True
    # every lane any client names must be a real registry lane
    store = _intent_store(tmp_path)
    for policy in store.clients.values():
        assert set(policy.lanes) <= set(LANES)


def test_clients_example_file_shape():
    # The in-repo example is a template (real file lives on VM103);
    # what must hold here: it loads through the real loader, names the
    # four known clients, and its crm policy grants no public lane and
    # no premium.
    store = load_clients(SRC / "clients.example.json")
    assert set(store.clients) == {"hermes", "openclaw", "n8n", "crm"}
    assert store.get("crm").lanes == ("private-free", "paid")
    assert store.get("crm").premium_allowed is False
    assert store.get("openclaw").premium_allowed is True
    for policy in store.clients.values():
        assert set(policy.lanes) <= set(LANES)


# ----------------------------------------------------------------------
# selection-level smoke tests (recording MockTransport, no network)
# ----------------------------------------------------------------------

def _completion(model: str) -> dict:
    return {
        "id": "chatcmpl-smoke", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant",
                                 "content": f"answer from {model}"}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10,
                  "total_tokens": 110},
    }


def build_smoke_app(tmp_path: Path, registry_path=None):
    """Production registry + Nov-12-intent clients + a fake key for
    EVERY provider, upstream recording which model was called.
    `registry_path` overrides the production file for tests whose
    premise is a configuration fact that changed (the registry_variant
    pattern — e.g. the v0.10.2-disabled north-mini entry)."""
    clients = json.loads(json.dumps(INTENT_CLIENTS))
    clients["clients"].append(
        {"id": "publicprobe", "key_sha256": _sha("publicprobe-test-key"),
         "default_data_class": "public",
         "lanes": ["private-free", "paid", "public-only-free"],
         "premium_allowed": False, "daily_target_usd": 1.0})
    clients_file = tmp_path / "clients.json"
    clients_file.write_text(json.dumps(clients))
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(200, json=_completion(body["model"]))

    cfg = GatewayConfig(
        state_dir=tmp_path / "state",
        clients_path=clients_file,
        registry_path=registry_path or (SRC / "registry.json"),
        provider_keys=dict(ALL_PROVIDER_KEYS),
    )
    app = create_app(cfg, upstream_transport=httpx.MockTransport(handler))
    return app, calls


def _auth(who: str) -> dict:
    return {"Authorization": f"Bearer {who}-test-key"}


def _last_record(app):
    return app.state.telemetry.recent(0)[-1]


def test_shadow_sensitive_never_selects_public_or_excluded(tmp_path):
    app, _calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/shadow", json=chat_body(SENSITIVE_TEXT),
                    headers={**_auth("hermes"), **L4})
    assert r.status_code == 200
    d = r.json()
    assert d["data_class"] == "sensitive"
    candidate_ids = [c["model"] for c in d["candidates"]]
    assert candidate_ids, "sensitive turn must still have candidates"
    # no public-only-free entry is ever a sensitive candidate
    assert not (set(candidate_ids) & set(PUBLIC_FREE_IDS))
    assert all(c["lane"] != "public-only-free" for c in d["candidates"])
    # no sensitive-excluded entry either, in any pass
    assert not (set(candidate_ids) & set(SENSITIVE_EXCLUDED_IDS))
    skipped = {(s["model"], s["reason"]) for s in d["skipped"]}
    for entry_id in PUBLIC_FREE_IDS:
        # selection checks `enabled` before the lane rule, so a
        # disabled public entry (lfm-2.5 — the 2026-11-15 staged
        # adds were enabled 2026-11-17) reports "disabled"; every
        # enabled public entry must report
        # the sensitive lane exclusion itself
        reason = "sensitive_public_lane" \
            if BY_ID[entry_id].enabled else "disabled"
        assert (entry_id, reason) in skipped
    for entry_id in SENSITIVE_EXCLUDED_IDS:
        # selection checks `enabled` before the exclusion flag, so the
        # one disabled entry reports "disabled"; every enabled flagged
        # entry must report the exclusion itself
        reason = "sensitive_spillway_excluded" \
            if BY_ID[entry_id].enabled else "disabled"
        assert (entry_id, reason) in skipped


def test_shadow_public_client_can_select_public_only_free(tmp_path):
    app, _calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/shadow",
                    json=chat_body("summarise this public press release"),
                    headers=_auth("publicprobe"))
    assert r.status_code == 200
    d = r.json()
    assert d["data_class"] == "public"
    candidate_ids = {c["model"] for c in d["candidates"]}
    # every enabled public-only-free entry is lane-eligible for a
    # public turn: it is either a candidate, or it is filtered by the
    # QUALITY floor for this L2 chat task (the floor-seeded minis —
    # gpt-oss-20b's CF route and the sub-3-quality expansion entries —
    # exist for the easiest classes only, by design). A lane or
    # privacy skip here would be a regression; a quality skip is the
    # seeded intent proving itself.
    skipped = {(s["model"], s["reason"]) for s in d["skipped"]}
    for entry_id in PUBLIC_FREE_IDS:
        if entry_id in candidate_ids:
            continue
        if not BY_ID[entry_id].enabled:
            # disabled public entries (lfm-2.5 — the 2026-11-15
            # staged adds were enabled 2026-11-17) skip as
            # "disabled", never as candidates
            assert (entry_id, "disabled") in skipped, entry_id
            continue
        assert (entry_id, "quality_below_required") in skipped, entry_id
        assert BY_ID[entry_id].quality_for("chat") < 3, entry_id
    # and the quality-eligible majority really are candidates
    eligible = {i for i in PUBLIC_FREE_IDS
                if BY_ID[i].enabled and BY_ID[i].quality_for("chat") >= 3}
    assert eligible <= candidate_ids


def test_shadow_crm_candidates_have_no_public_lane(tmp_path):
    app, _calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/shadow", json=chat_body("draft a follow-up email"),
                    headers=_auth("crm"))
    assert r.status_code == 200
    d = r.json()
    assert all(c["lane"] != "public-only-free" for c in d["candidates"])
    skipped = {(s["model"], s["reason"]) for s in d["skipped"]}
    for entry_id in PUBLIC_FREE_IDS:
        # as in the sensitive test: `enabled` is checked before the
        # lane rule, so disabled public entries report "disabled"
        reason = "lane_not_allowed" \
            if BY_ID[entry_id].enabled else "disabled"
        assert (entry_id, reason) in skipped


def test_public_client_auto_request_served_by_public_only_free(tmp_path):
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body("hello, summarise the weather news"),
                    headers=_auth("publicprobe"))
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Lane"] == "public-only-free"
    assert r.headers["X-Sovereign-Model"] in PUBLIC_FREE_IDS
    assert len(calls) == 1


# pin target -> the client whose lane list admits the entry
PIN_CASES = {
    "cerebras/gpt-oss-120b": "hermes",
    # novita/gpt-oss-120b left this map 2026-11-27 (v0.10.3):
    # disabled on error-body proof — a disabled route has no serve
    # to pin (J-1 covers the dropped-pin behavior)
    "zai/glm-4.7-flash": "hermes",
    "google/gemini-3.5-flash-lite": "hermes",
    "cloudflare/gpt-oss-120b": "hermes",
    "cloudflare/glm-4.7-flash": "hermes",
    "mistral/mistral-large": "hermes",
    "mistral/codestral": "hermes",
    # meta/muse-spark-1.1 left this map 2026-11-27 (v0.10.3):
    # disabled on error-body proof — no serve to pin
    # free-catalog expansion 2026-11-12 — enabled routes only (the
    # five disabled ones have no serve to pin)
    "zai/glm-4.5-flash": "hermes",
    "zai/glm-4.6v-flash": "hermes",
    "cloudflare/llama-4-scout": "hermes",
    "cloudflare/qwen3.8-27b": "hermes",
    "cloudflare/gpt-oss-20b": "hermes",
    "cloudflare/mistral-small-3.1": "hermes",
    "openrouter/nemotron-3.5-lightning-free": "hermes",
    "openrouter/nemotron-3-nano-omni-free": "hermes",
    "openrouter/ernie-5.5-flash-free": "hermes",
    # openrouter/flint-free left this map 2026-12-09: disabled on
    # upstream delisting — a disabled route has no serve to pin
    "openrouter/lfm-3-1.7b-free": "hermes",
    # openrouter/lfm-2.5-2.6b-free left this map 2026-11-15: disabled
    # (upstream model id deleted) — a disabled route has no serve to pin
    "openrouter/nemotron-3-ultra-free": "hermes",
    "openrouter/nemotron-3.5-super-vl-free": "hermes",
    "openrouter/free-router": "hermes",
    # expansion phase 2 (2026-11-12) — enabled routes only
    "openrouter/deepseek-v4-flash": "hermes",
    "openrouter/glm-5.3-flash": "hermes",
    "openrouter/qwen3.8-flash": "hermes",
    "openrouter/gemini-3.1-flash-lite": "hermes",
    "openrouter/llama-4-maverick": "hermes",
    "openrouter/claude-haiku-5.5": "hermes",
    "siliconflow/qwen3-32b": "hermes",
    "siliconflow/deepseek-v3.2": "hermes",
    "siliconflow/deepseek-v4-flash": "hermes",
    "deepinfra/gpt-oss-120b": "hermes",
    "deepinfra/deepseek-v4-flash-0731": "hermes",
    "deepinfra/llama-3.1-8b-turbo": "hermes",
    "deepinfra/mistral-small-24b": "hermes",
    "deepinfra/qwen3.8-27b": "hermes",
    # novita/llama-3.1-8b + novita/glm-4.7-flash + novita/kimi-k2.5
    # left this map 2026-12-01 (registry fix list): disabled on
    # error-body/probe proof — no serve to pin
    "novita/qwen3.8-flash": "hermes",
    "novita/deepseek-v4-flash-0731": "hermes",
    "novita/qwen3.8-27b": "hermes",
    "novita/glm-4.6": "hermes",
    "huggingface/glm-5.3-flash": "hermes",
    "huggingface/qwen3.8-27b": "hermes",
    "mistral/mistral-small": "hermes",
    "mistral/ministral-8b": "hermes",
    "mistral/mistral-medium": "hermes",
    "groq/qwen3.6-27b": "hermes",
    "zai/glm-4.6": "hermes",
    "zai/glm-5.3-flash": "hermes",
    # meta/muse-spark-1.2 left this map 2026-11-27 (v0.10.3):
    # disabled on error-body proof — no serve to pin
    "cerebras/qwen-3.8-27b": "hermes",
    # aion/aion-3.5-mini + aion/aion-2.0 left this map 2026-11-15
    # (v0.9.1, F-17): disabled — a disabled route has no serve to pin
    "nvidia/nemotron-3.5-lightning": "hermes",
    "nvidia/nemotron-3-nano-omni": "hermes",
    "google/gemini-3.1-flash-lite": "hermes",
}


@pytest.mark.parametrize("entry_id", sorted(PIN_CASES))
def test_pin_new_entry_serves_that_entry(tmp_path, entry_id):
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body("say hi", model=entry_id),
                    headers=_auth(PIN_CASES[entry_id]))
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Model"] == entry_id
    assert [c["model"] for c in calls] == [BY_ID[entry_id].model]


def test_pin_meta_is_403_for_hermes(tmp_path):
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body("say hi", model="meta/muse-spark-1.1"),
                    headers=_auth("hermes"))
    assert r.status_code == 403
    assert calls == []


def test_pin_public_entry_is_403_for_crm(tmp_path):
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body("say hi",
                                   model="google/gemini-3.5-flash-lite"),
                    headers=_auth("crm"))
    assert r.status_code == 403
    assert calls == []


def test_pin_phase2_public_entry_is_403_for_crm(tmp_path):
    # phase 2 added new public-only-free providers (aion, nvidia);
    # crm's lane list did not change, so the refusal must cover them
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body("say hi", model="aion/aion-2.0"),
                    headers=_auth("crm"))
    assert r.status_code == 403
    assert calls == []


# A long-form drafting request, phrased to classify as plain chat
# (no infra/code/reasoning trigger terms): the Article Engine's work
# shape. Rules classify it chat at L2, whose required quality floor
# is 3 — one above north-mini-code-free's corrected chat score.
DRAFTING_TEXT = (
    "Draft a complete article about autumn marketing trends for "
    "small retailers. Return structured JSON with a headline, a "
    "short summary, and five sections of body copy, each section "
    "at least three paragraphs long, written for a general audience."
)


def test_shadow_drafting_class_excludes_north_mini_code(tmp_path):
    # Premise (2026-11-27, v0.10.2): north-mini is DISABLED in the
    # production registry (upstream deleted); the mechanism under
    # test is the 2026-11-12 quality correction, so the variant
    # re-enables the entry and the exclusion must come from quality.
    app, _calls = build_smoke_app(
        tmp_path, registry_path=registry_variant(
            tmp_path, enable=("openrouter/north-mini-code-free",)))
    with TestClient(app) as tc:
        r = tc.post("/v1/shadow", json=chat_body(DRAFTING_TEXT),
                    headers=_auth("hermes"))
    assert r.status_code == 200
    d = r.json()
    assert d["task_class"] == "chat"
    assert d["level"] >= 2  # drafting floor (3) exceeds its chat 2
    candidate_ids = [c["model"] for c in d["candidates"]]
    assert "openrouter/north-mini-code-free" not in candidate_ids
    skipped = {(s["model"], s["reason"]) for s in d["skipped"]}
    assert ("openrouter/north-mini-code-free",
            "quality_below_required") in skipped


def test_shadow_simple_chat_can_include_north_mini_code(tmp_path):
    # L1 simple chat has required floor 2 — exactly its corrected
    # chat score — so the model stays reachable for the trivial
    # turns it is genuinely fine at (and its code class is intact).
    # Premise (2026-11-27, v0.10.2): re-enabled via variant — the
    # production entry is disabled (upstream deleted).
    app, _calls = build_smoke_app(
        tmp_path, registry_path=registry_variant(
            tmp_path, enable=("openrouter/north-mini-code-free",)))
    with TestClient(app) as tc:
        r = tc.post("/v1/shadow",
                    json=chat_body("hello, how are you today?"),
                    headers=_auth("hermes"))
    assert r.status_code == 200
    d = r.json()
    assert d["task_class"] == "chat" and d["level"] == 1
    candidate_ids = [c["model"] for c in d["candidates"]]
    assert "openrouter/north-mini-code-free" in candidate_ids


@pytest.mark.parametrize("entry_id", ["cerebras/gpt-oss-120b",
                                      # novita/gpt-oss-120b retired
                                      # 2026-11-27 (v0.10.3): the entry is
                                      # DISABLED now, so its pin drops as
                                      # pin_blocked:disabled (J-1) before
                                      # the sensitive-exclusion premise
                                      # this test exercises
                                      "mistral/mistral-large",
                                      "mistral/codestral",
                                      # phase 2 flagged entries
                                      "openrouter/claude-haiku-5.5",
                                      # novita/kimi-k2.5 retired
                                      # 2026-12-01 (registry fix list):
                                      # the entry is DISABLED now, so
                                      # its pin drops as
                                      # pin_blocked:disabled (J-1) before
                                      # the sensitive-exclusion premise
                                      # this test exercises
                                      "zai/glm-4.6",
                                      "cerebras/qwen-3.8-27b"])
def test_sensitive_pin_of_excluded_new_entry_never_serves_it(tmp_path,
                                                             entry_id):
    app, calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body(SENSITIVE_TEXT, model=entry_id),
                    headers={**_auth("hermes"), **L4})
    assert r.status_code == 200
    # the flagged entry is not resurrected by the pin; the private-free
    # lane serves instead (mirrors the siliconflow pin regression)
    assert r.headers["X-Sovereign-Model"] == "groq/gpt-oss-120b"
    assert [c["model"] for c in calls] == ["openai/gpt-oss-120b"]
    rec = _last_record(app)
    assert rec.data_class == "sensitive"
    assert {"model": entry_id,
            "reason": "sensitive_spillway_excluded"} in rec.skipped


def test_sensitive_auto_request_served_on_private_free(tmp_path):
    app, _calls = build_smoke_app(tmp_path)
    with TestClient(app) as tc:
        r = tc.post("/v1/chat/completions",
                    json=chat_body(SENSITIVE_TEXT),
                    headers={**_auth("hermes"), **L4})
    assert r.status_code == 200
    assert r.headers["X-Sovereign-Lane"] == "private-free"
    rec = _last_record(app)
    assert rec.data_class == "sensitive"
    assert rec.model not in SENSITIVE_EXCLUDED_IDS
    assert rec.model not in PUBLIC_FREE_IDS
