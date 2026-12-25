"""Model Registry v2 for Sovereign Router v0.5.

Extends the v0.3/v0.4 schema per spec ("Model registry v2"):

  * ``lane``: private-free | public-only-free | paid | premium
  * ``quality``: map of task class -> score 1..5
    (chat, infra, code, reasoning, long-context — plus ``tooling``,
    the measured-only sixth dimension added in v0.9.0: a tooling score
    exists on an entry ONLY when the tooling battery measured it;
    entries without one are unmeasured and selection falls back for
    them exactly as before — see ``ModelEntry.tooling_quality`` and
    the gateway's ``_selection_quality``)
  * ``cached_input_usd_per_million``: cached-input price per 1M tokens
    (e.g. DeepInfra bills cached input at 20% of the normal rate).
    v0.8.3: the gateway parses cached-token counts from every upstream
    usage shape and ``estimate_cost`` applies this rate; ``None`` means
    the provider publishes no cached-input rate for the model, and
    cached tokens then price at the full input rate (never assumed
    free, never assumed discounted).
  * ``latency_p50_ms``
  * ``spend_alert_usd``: monthly alert level for paid entries. This is an
    alert, never a cap (spec decision 2026-10-31: spending is not capped).
  * ``extra_body``: provider-specific request fields, e.g. OpenRouter's
    ``data_collection=deny``.
  * ``probe``: weekly probe description; a failed probe marks the entry
    candidate until re-verified.
  * ``verified_until``: ISO date; entries past it are skipped as unverified.
  * ``limits``: real provider windows (rpm/tpm/rpd/tpd) enforced by the
    quota store — reaching one moves traffic to the next model.
  * ``sensitive_cleared``: provider cleared by the owner to receive
    data_class=sensitive prompts. Default False for every lane; until the
    owner clears one, sensitive requests are confined to private lanes.
  * ``completion_tokens_param``: the upstream rejects ``max_tokens`` and
    requires the output budget as ``max_completion_tokens`` (OpenAI's
    gpt-5.5; live-diagnosed 2026-11-03 — every premium call 400'd on the
    old parameter name). The gateway renames the field for these entries.
  * ``reasoning``: the model may spend its output budget on hidden
    reasoning before any visible content, so a small budget can come back
    as finish_reason=length with no content. On that validation failure
    the gateway retries the same model once with a doubled budget before
    escalating (fix pass 2026-11-03).
  * ``spillway_sensitive_excluded``: per-model sensitive exclusion
    (gateway v0.5.6, 2026-11-07). The v0.5.5 spillway relaxes the
    sensitive provider-clearance wall for the paid + premium pool as
    a whole, but a flagged entry is NEVER a candidate for a
    data_class=sensitive request in any pass — its provider's data
    posture was reviewed and not cleared for sensitive traffic
    (SiliconFlow: training not contractually prohibited, retention
    unspecified, no ZDR — probe 2026-11-07). Non-sensitive requests
    are unaffected; the entry keeps its normal cost-order position.
  * ``rescue_eligible``: REMOVED in gateway v0.5.5 (2026-11-07). The
    v0.5.3 sensitive no-candidate rescue it pinned (to premium/gpt-5.5)
    was generalised into the free-first / paid-spillway waterfall by
    the owner's ruling of 2026-11-07; gpt-5.5's last-resort position
    is now expressed by its price in the spillway's cost order, not by
    a flag. Registry files still carrying the key load unchanged
    (unknown keys are ignored by the loader).

Provider API keys are NOT part of the registry. They live as mode-600
files in the state directory (``keys/<provider>.key``), read at startup
by the gateway, and never appear in the registry, compose files or logs.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

# v0.16.0 Phase 1 (Leaf 01): canonical capability values. Reserved but not
# yet exercised: tts, stt, video_gen.
CANONICAL_CAPABILITIES = ("chat", "tool_calling", "embeddings")
RESERVED_CAPABILITIES = ("tts", "stt", "video_gen")

# Top-level model_sets (v0.16.0 Phase 1). Each set selects entries by a
# documented policy; the capabilities field is declarative metadata for the
# set as a whole.
DEFAULT_MODEL_SETS: dict[str, dict[str, Any]] = {
    "sovereign/cheap": {
        "selection_policy": "free_first",
        "capabilities": ["chat", "embeddings"],
    },
    "sovereign/strong": {
        "selection_policy": "quality_first",
        "capabilities": ["chat", "tool_calling"],
    },
    "sovereign/premium": {
        "selection_policy": "premium_only",
        "capabilities": ["chat", "tool_calling"],
    },
}

# New-style automatic probe block keys (v0.16.0 Phase 1). A probe dict in an
# entry may be either the legacy descriptive block (kind/prompt/cadence/max_tokens)
# or the new measured block; an entry with NO probe at all is unprobed.
PROBE_SCHEMA_KEYS = (
    "tool_call_ok", "json_ok", "reasoning_leak", "ttft_ms", "tps", "probed_at",
)

LANES = ("private-free", "public-only-free", "paid", "premium")
FREE_LANES = ("private-free", "public-only-free")
TASK_CLASSES = ("chat", "infra", "code", "reasoning", "long-context",
                "tooling")
# The five classes every entry is hand-rated on at enrollment. `tooling`
# is deliberately NOT one of them: it is measured-only (v0.9.0, Cycle 1
# aspect F / NEXT plan §2d) — seeded exclusively by the tooling battery,
# never hand-entered and never inherited from another class.
BASE_TASK_CLASSES = ("chat", "infra", "code", "reasoning", "long-context")

# Default OpenAI-compatible base URLs per provider. An entry may override
# with its own ``base_url`` (e.g. a self-hosted endpoint).
PROVIDER_BASE_URLS: dict[str, str] = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai",
    "ollama": "https://ollama.com/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "siliconflow": "https://api.siliconflow.com/v1",
    # v0.10.8 (ROUTER-KEYS-20261127): both verified 2026-11-27 against the
    # providers' public /models endpoints and docs. Kilo also answers on
    # https://api.kilo.ai/api/openrouter (same catalog); its docs name
    # ai-gateway.kilo.ai/api/v1 as the gateway base, so that is used.
    "orcarouter": "https://api.orcarouter.ai/v1",
    "kilo": "https://ai-gateway.kilo.ai/api/v1",
}


@dataclass
class ModelEntry:
    id: str                                  # registry id, e.g. "groq/gpt-oss-120b"
    provider: str                            # credential / quota bucket
    model: str                               # upstream model name
    lane: str
    quality: dict[str, int]                  # task class -> 1..5
    context_tokens: int
    input_usd_per_million: float = 0.0
    output_usd_per_million: float = 0.0
    cached_input_usd_per_million: Optional[float] = None
    latency_p50_ms: Optional[int] = None
    spend_alert_usd: Optional[float] = None
    extra_body: dict[str, Any] = field(default_factory=dict)
    verified_until: Optional[str] = None     # ISO date "YYYY-MM-DD"
    limits: dict[str, Any] = field(default_factory=dict)
    base_url: Optional[str] = None
    supports_vision: bool = False
    supports_tools: bool = True
    sensitive_cleared: bool = False
    spillway_sensitive_excluded: bool = False
    # v0.14.0: serves only data_class=public requests, never internal or
    # sensitive ones, pinned or not. Set on every automatically added free
    # model (owner go 2026-12-09): nobody has reviewed its data terms.
    public_data_only: bool = False
    completion_tokens_param: bool = False
    reasoning: bool = False
    enabled: bool = True
    notes: str = ""
    # Price provenance (v0.7.0, Cycle 1 aspects B/C): every entry carrying
    # a non-zero price records where the price came from, when it was last
    # confirmed against that source, and how much to trust it:
    #   verified -- read from the provider's own published source
    #   observed -- confirmed by what probes were actually billed
    #   seeded   -- carried from a spec table / another provider's listing,
    #               not yet confirmed against the provider's own source
    price_source: Optional[str] = None
    price_verified_at: Optional[str] = None
    price_confidence: Optional[str] = None
    # Shared-quota pool membership (v0.7.0): entries whose provider limits
    # are really one account-level pool (e.g. OpenRouter :free) name the
    # pool so selection and accounting can treat the pool, not the entry,
    # as the scarce resource. None = the entry's own limits are its own.
    quota_pool_id: Optional[str] = None
    # Tooling-score provenance (v0.9.0): set exactly when quality carries
    # a `tooling` score — names the battery run that measured it (e.g.
    # "tooling-battery:2026-11-13"). A tooling score without provenance
    # is a registry invariant violation (aspect B battery): scores are
    # derived by the battery's rubric, never hand-entered.
    tooling_source: Optional[str] = None
    # v0.16.0 Phase 1 (Leaf 01): declarative capability metadata. `capabilities`
    # defaults to chat-only; `modality` defaults to "chat". `probe` holds the
    # measured probe block {tool_call_ok, json_ok, reasoning_leak, ttft_ms, tps,
    # probed_at}; absent value == unprobed (call `probe_is_unprobed`).
    capabilities: list[str] = field(default_factory=lambda: ["chat"])
    modality: str = "chat"
    probe: dict[str, Any] = field(default_factory=dict)

    # -- derived helpers -------------------------------------------------
    @property
    def is_free(self) -> bool:
        return self.lane in FREE_LANES

    @property
    def effective_base_url(self) -> str:
        return self.base_url or PROVIDER_BASE_URLS.get(self.provider, "")

    def quality_for(self, task_class: str) -> int:
        """Quality for a task class; falls back to the entry's minimum
        known quality so an unrated class is never over-trusted."""
        if task_class in self.quality:
            return int(self.quality[task_class])
        if self.quality:
            return min(int(v) for v in self.quality.values())
        return 1

    def tooling_quality(self) -> Optional[int]:
        """The MEASURED tooling score (v0.9.0), or None when this entry
        has never been measured by the tooling battery.

        Deliberately separate from quality_for(): quality_for's
        min-known fallback would silently invent a tooling score from
        other classes, which is exactly what the dimension exists to
        prevent (NEXT plan §2d: a tooling score is earned by measured
        tool-call evidence, never inherited). Callers that rank tool
        turns must handle None explicitly — the gateway's fallback for
        None is "rank exactly as before the dimension existed"."""
        value = self.quality.get("tooling")
        return int(value) if value is not None else None

    def is_verified(self, now: Optional[float] = None) -> bool:
        if not self.verified_until:
            return True
        today = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
        return self.verified_until >= today

    def estimate_cost(self, input_tokens: int, output_tokens: int,
                      cached_tokens: int = 0) -> float:
        """USD cost with cached-input pricing applied when configured."""
        cached = min(cached_tokens, input_tokens)
        fresh = input_tokens - cached
        cached_rate = self.cached_input_usd_per_million
        if cached_rate is None:
            cached_rate = self.input_usd_per_million
        return (
            fresh * self.input_usd_per_million
            + cached * cached_rate
            + output_tokens * self.output_usd_per_million
        ) / 1_000_000.0


@dataclass
class Registry:
    entries: list[ModelEntry]
    # v0.16.0 Phase 1 (Leaf 01): top-level model sets. Defaults to the three
    # builtin sets with their documented policies/capabilities.
    model_sets: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {k: dict(v) for k, v in DEFAULT_MODEL_SETS.items()}
    )

    def get_model_sets(self) -> dict[str, dict[str, Any]]:
        """Return the model sets as {name: {selection_policy, capabilities}}.

        The returned mapping is a shallow copy, so callers may read but not
        mutate the registry's sets; looking up an unknown name raises KeyError.
        """
        return {k: dict(v) for k, v in self.model_sets.items()}

    def get(self, entry_id: str) -> Optional[ModelEntry]:
        """Resolve an entry by registry id or by upstream model string.

        Two passes, so the result NEVER depends on registry file order
        (Cycle 1 aspect B.3 / failure F-02): an exact id match anywhere in
        the registry wins over a model-string match anywhere. A model
        string resolves only when exactly one entry carries it; an
        ambiguous model string (two routes to the same upstream model)
        returns None rather than whichever entry happens to be first.
        """
        for e in self.entries:
            if e.id == entry_id:
                return e
        matches = [e for e in self.entries if e.model == entry_id]
        if len(matches) == 1:
            return matches[0]
        return None

    def by_provider(self, provider: str) -> list[ModelEntry]:
        return [e for e in self.entries if e.provider == provider]


_ENTRY_REQUIRED = ("id", "provider", "model", "lane", "quality", "context_tokens")


def probe_is_unprobed(probe: Any) -> bool:
    """True when a probe block carries no measured result.

    A probe block may be absent (None / {}) or a legacy descriptive block
    (kind/prompt/cadence/max_tokens). It is "probed" only when it carries the
    v0.16.0 measured fields (any of tool_call_ok / json_ok / reasoning_leak /
    ttft_ms / tps / probed_at).
    """
    if not probe:
        return True
    if not isinstance(probe, dict):
        return True
    return not any(k in probe for k in PROBE_SCHEMA_KEYS)


def validate_entry(raw: dict[str, Any]) -> ModelEntry:
    missing = [k for k in _ENTRY_REQUIRED if k not in raw]
    if missing:
        raise ValueError(f"registry entry missing fields {missing}: {raw.get('id')!r}")
    if raw["lane"] not in LANES:
        raise ValueError(f"entry {raw['id']!r}: lane {raw['lane']!r} not in {LANES}")
    quality = raw["quality"]
    if not isinstance(quality, dict) or not quality:
        raise ValueError(f"entry {raw['id']!r}: quality must be a non-empty map")
    for cls, score in quality.items():
        if cls not in TASK_CLASSES:
            raise ValueError(f"entry {raw['id']!r}: unknown task class {cls!r}")
        if not (1 <= int(score) <= 5):
            raise ValueError(f"entry {raw['id']!r}: quality[{cls}]={score} outside 1..5")
    # v0.16.0 Phase 1 (Leaf 01): capability validation + backward-compat
    # defaults. Entries missing `capabilities`/`modality` load with defaults
    # (chat-only, "chat"); an unknown capability value is a load-time error.
    capabilities = raw.get("capabilities", ["chat"])
    if not isinstance(capabilities, list):
        raise ValueError(
            f"entry {raw.get('id')!r}: capabilities must be a list, got "
            f"{type(capabilities).__name__}"
        )
    for cap in capabilities:
        if cap not in CANONICAL_CAPABILITIES:
            raise ValueError(
                f"entry {raw.get('id')!r}: unknown capability {cap!r} "
                f"(canonical: {CANONICAL_CAPABILITIES})"
            )
    known = set(ModelEntry.__dataclass_fields__)
    kwargs = {k: v for k, v in raw.items() if k in known}
    # v0.16.0 Phase 1 (Leaf 01): the `probe` field exposes only the measured
    # probe block. Legacy descriptive blocks (kind/prompt/cadence/max_tokens)
    # in the seed carry no measured result, so they load as the value {} —
    # i.e. unprobed — rather than as a new-style measured probe.
    if "probe" in kwargs and probe_is_unprobed(kwargs["probe"]):
        # Legacy descriptive probe (kind/prompt/cadence/max_tokens) or absent —
        # expose as {} = unprobed, not as a measured block.
        kwargs["probe"] = {}
    return ModelEntry(**kwargs)


def load_registry(path: str | Path) -> Registry:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("registry file must be a JSON object with 'models'")
    raw_entries = data["models"]
    entries = [validate_entry(r) for r in raw_entries]
    ids = [e.id for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate registry entry ids")
    pairs = [(e.provider, e.model) for e in entries]
    if len(pairs) != len(set(pairs)):
        dup = next(p for p in set(pairs) if pairs.count(p) > 1)
        raise ValueError(
            f"duplicate (provider, model) pair in registry: {dup} — two "
            "entries for one upstream route make resolution and "
            "accounting ambiguous"
        )
    # Top-level model_sets (v0.16.0 Phase 1). Absent in the file -> the three
    # builtin sets. Present -> every named set must be one of the builtins and
    # carry valid capabilities; an unknown set name is a load-time error.
    raw_sets = data.get("model_sets", DEFAULT_MODEL_SETS)
    if not isinstance(raw_sets, dict):
        raise ValueError("model_sets must be a JSON object mapping name -> spec")
    model_sets: dict[str, dict[str, Any]] = {}
    for name, spec in raw_sets.items():
        if name not in DEFAULT_MODEL_SETS:
            raise ValueError(
                f"unknown model set {name!r} (known: "
                f"{sorted(DEFAULT_MODEL_SETS)})"
            )
        if not isinstance(spec, dict):
            raise ValueError(f"model set {name!r}: spec must be an object")
        caps = spec.get("capabilities", [])
        if not isinstance(caps, list):
            raise ValueError(f"model set {name!r}: capabilities must be a list")
        for cap in caps:
            if cap not in CANONICAL_CAPABILITIES:
                raise ValueError(
                    f"model set {name!r}: unknown capability {cap!r} "
                    f"(canonical: {CANONICAL_CAPABILITIES})"
                )
        # Keep only the two documented fields; fall back to builtin defaults
        # for any absent field.
        model_sets[name] = {
            "selection_policy": spec.get(
                "selection_policy",
                DEFAULT_MODEL_SETS[name]["selection_policy"],
            ),
            "capabilities": caps
            or DEFAULT_MODEL_SETS[name]["capabilities"],
        }
    if set(model_sets) != set(DEFAULT_MODEL_SETS):
        raise ValueError(
            "model_sets must define exactly the builtin sets "
            f"({sorted(DEFAULT_MODEL_SETS)}); got {sorted(model_sets)}"
        )
    return Registry(entries=entries, model_sets=model_sets)
