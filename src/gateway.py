"""Sovereign Router v0.5 — gateway application.

One OpenAI-compatible endpoint for OpenClaw, Hermes and n8n that sends
every request to the cheapest model able to do it well (spec v0.5.3).

Pipeline (spec "Request pipeline"):
  auth -> normalize -> sensitivity scan -> profile -> classify ->
  sticky check -> candidate selection -> cost governor steering ->
  execute with failover -> validate + escalate -> respond with route
  headers, finalize usage/cost, write one JSON route line.

Error contract (spec "Interfaces"):
  * 429 with Retry-After + skip reasons ONLY when every candidate is
    rate-limited by its provider or failing;
  * 503 ``no_eligible_model`` when selection (spillway included)
    yields zero candidates for ELIGIBILITY reasons — sensitivity
    wall, context fit, quality floor, disabled/excluded entries —
    and nothing was rate-limited or attempted (v0.15.2: the
    Dec 15–16 incident, where sensitive long-context turns were
    told "rate-limited" while no limit existed);
  * 413 ONLY when no eligible model can ever fit the request;
  * 403 for lanes the client may not use (incl. explicit premium without
    permission, and an active manual killswitch).
  * A request is NEVER refused for budget reasons.

Free-first / paid-spillway waterfall (v0.5.5, owner ruling 2026-11-07):
  candidate selection is free-first and unchanged; when it yields ZERO
  eligible candidates — or every candidate fails upstream — ONE
  spillway pass over the paid + premium entries (the gateway's normal
  cost order, cheapest paid first) may serve the turn instead of a
  429. In that pass ONLY, the sensitive provider-clearance wall and
  the per-client premium gate are relaxed (the owner cleared paid
  providers for sensitive data as the spillway of last resort);
  quality, tools, context, verification and provider rate limits
  still bind, and the governor's emergency paid-lane switch still
  vetoes. Spillway serves are recorded as escalations with the reason
  "free_exhausted_paid_fallthrough". This generalises and replaces
  the v0.5.3 sensitive no-candidate rescue — one mechanism, not two.
  Auto-selection includes model strings that are neither an alias
  nor a registry id (v0.15.2, owner order 2026-12-16): normal
  selection always treated those as auto, but the spillway gate
  required an alias, so Hermes' production model string never
  spilled and zero-eligible sensitive long-context turns hard-failed.
  Explicit pins and explicit premium still never spill. The same
  order cleared deepinfra in ``sensitive_cleared_providers``
  fleet-wide (production clients.json — the F-15 decision held
  since 2026-11-15): cleared-provider sensitive serves are inside
  the wall and raise no sensitive_no_cleared_provider alert.

Never-dead-end cascade (v0.15.2, owner ruling 2026-12-16): the
  cascade never terminates in an eligibility hard-fail while any
  model in the registry can serve the turn — free
  exhausted/ineligible, then cheap, then premium regardless of
  price (premium opens as last resort for hermes too, positioned
  after PAID_ATTEMPTS_BEFORE_PREMIUM paid attempts inside the
  depth cap), then a quality-floor-relaxed rung (best available
  quality first), and finally — sensitive turns only — the
  sensitivity-excluded rung: when the only fitting models are
  ``spillway_sensitive_excluded``, the best-fitting excluded model
  serves as absolute last resort and an alert names the
  provider/model ("Serve it — getting the job done wins, alert
  me", 2026-12-16). The wall steers every earlier rung; it yields
  only when the alternative is a dead turn. Context fit, tools
  support, provider keys, per-client model exclusions and the
  emergency paid-lane veto still bind at every rung.

SiliconFlow non-sensitive paid slot (v0.5.6, owner ruling 2026-11-07):
  SiliconFlow joins the paid pool at half of Z.ai direct's GLM-5.3
  price, but its data posture was graded UNCLEAR by the 2026-11-07
  probe (training never explicitly prohibited, retention unspecified,
  no ZDR), so it must never receive a sensitive-classified turn —
  including via the spillway, whose whole point is relaxing the
  clearance wall. Registry entries carry ``spillway_sensitive_excluded``
  for this: candidate selection drops a flagged entry for sensitive
  requests in EVERY pass (normal, spillway, shadow, explicit pins),
  while non-sensitive requests see it in its normal cost-order
  position. The same change makes a provider with no usable key
  loaded (missing/empty ``keys/<provider>.key``) skip at selection
  time (``provider_key_missing``) instead of burning a failover
  attempt on an unauthenticated upstream call — SiliconFlow ships
  keyless until the owner's key lands, and must be invisible until
  then, never an error source.

Warn-only emergency + dead-lane alerts (v0.5.7, owner ruling
2026-11-09): the $25/day emergency point is an ALERT, never a cutoff —
the 2026-11-09 incident (DeepInfra out of credits at 04:48, cascade
forced onto premium, hard switch tripped at 12:29 and removed every
paid rung at once, agents 429-walled) proved the hard switch defeats
the router's purpose. With SOVEREIGN_EMERGENCY_WARN_ONLY=1 the
governor warns and the cascade keeps walking in cost order. The same
build records a ``lane_dead`` alert the first time each day a model
returns an account-class upstream failure (401/402/403) or exhausts
its daily token cap, so a dead cheap rung surfaces within one
alert-chain poll instead of burning silently for hours.

True-cost ledger (v0.8.3, owner order 2026-11-13 — "ADJUST THE LEDGER
TO THE ACTUAL AMOUNT", reversing his 2026-11-12 ruling that this fix
was not necessary): the gateway parses cached-input token counts from
every upstream usage shape (OpenAI prompt_tokens_details, DeepSeek
prompt_cache_hit_tokens, Anthropic cache_read_input_tokens, Google
usageMetadata.cachedContentTokenCount) on BOTH the JSON and streaming
paths, records them on the route row and usage event, and prices them
at the entry's cached_input_usd_per_million rate (falling back to the
full input rate where the provider publishes no cached rate). Before
this, cached_tokens was 0 on effectively every row and cache-heavy
turns were priced as full-price misses — the phantom-dollar
overstatement proven against the provider consoles on 2026-11-12
(DeepSeek's 30-day actual $9.34 vs the ledger's $109.32 for V4 Pro on
2026-11-11 alone). History is NOT rewritten: pre-v0.8.3 route rows
remain ceiling estimates; dollars are actuals only from this deploy.

No startup patches: this is the v0.5 source tree (the v0.3.3 canary's
PATCH_V033 mechanism is gone). Provider keys are read once at startup
from mode-600 files in the state dir (``keys/<provider>.key``); they are
never in the registry, compose files, logs or this source tree.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from classifier import REQUIRED_QUALITY, Classifier
import operator_policy
from clients import ALIASES, ClientPolicy, ClientStore, extract_bearer_key, load_clients
from governor import EmergencyConfig, Governor
from pools import (DemotionTracker, classify_failure, classify_hang,
                   classify_length_finish, classify_length_no_content,
                   classify_slow,
                   classify_truncated_tool_call, pool_for)
from quota import AttemptEvent, QuotaStore, UsageEvent
from registry import FREE_LANES, ModelEntry, Registry, load_registry
import tiering
from sensitivity import ScanResult, scan_messages, scan_pii_messages
from spread import LoadSpreader, tier_of
from sticky import (StickyStore, TOOL_ERROR_BREAK_AFTER,
                    conversation_key)
from telemetry import RouteRecord, Telemetry
from toolstats import ToolErrorTracker
from validation import (ToolCallAssembler, validate_response,
                        validate_streamed_text_outcome)

VERSION = "0.15.4"
log = logging.getLogger("sovereign.gateway")

# Fields forwarded upstream (spec: "allowlisted fields"). Anything else
# a client sends is dropped so provider-specific junk cannot leak across
# providers when a request fails over.
# v0.6.1: reasoning_effort joins the allowlist — Meta's Muse Spark
# defaults an omitted effort to "high" and burns hundreds of hidden
# reasoning tokens per turn; until now a client-sent effort was dropped
# here and no registry entry could set one either, so Meta's documented
# control was unexercisable through the gateway (route-health
# diagnosis 2026-11-12, docs/cycles/route-health-investigation-protocol.md).
ALLOWED_FIELDS = {
    "messages", "temperature", "top_p", "max_tokens", "stream", "tools",
    "tool_choice", "response_format", "stop", "presence_penalty",
    "frequency_penalty", "seed", "user", "n", "reasoning_effort",
}
# Providers whose upstreams REJECT a top-level reasoning_effort field
# outright with HTTP 400 — and 400 is not in FAILOVER_STATUSES, so the
# poisoned field would fail the whole turn instead of failing over.
# upstream_body strips the field for these providers AFTER the
# extra_body merge, so neither a client nor a registry entry can leak
# it upstream. Evidence (2026-11-12, fix package v0.6.1; full table in
# docs/cycles/fix-package-v0.6.1-decision.md): Google — proven 400
# "Thinking budget is not supported for this model" on the Gemini
# OpenAI-compatible endpoint (protocol doc, probe G3). Mistral is
# handled in upstream_body rather than here because its validation is
# per-model (see _reasoning_effort_stripped). The other providers were
# probe-audited live from VM103 with the field set: accepted or
# ignored (cerebras, deepinfra, deepseek, groq, huggingface, novita,
# nvidia, openai, openrouter, siliconflow, aion); cloudflare, ollama
# and zai answered with account-level errors that do not implicate
# the field (dead neuron pool / no credits / overload).
REASONING_EFFORT_STRIPPED_PROVIDERS = {"google"}


def _reasoning_effort_stripped(entry: ModelEntry) -> bool:
    """True when a top-level reasoning_effort must not reach this
    entry's upstream (v0.6.1 poison-field guard; evidence above)."""
    if entry.provider in REASONING_EFFORT_STRIPPED_PROVIDERS:
        return True
    # Mistral validates reasoning_effort per model (live probes
    # 2026-11-12): ministral-8b rejects the field outright ("not
    # enabled for this model") and mistral-small / mistral-medium
    # reject the graded values, accepting only none/high — while
    # mistral-large (the registry's only reasoning-flagged Mistral
    # entry) accepts it. Strip for every Mistral entry that is not
    # reasoning-flagged; a lost client control on those entries is
    # cheaper than a 400 that fails the whole turn.
    if entry.provider == "mistral" and not entry.reasoning:
        return True
    return False


# ----------------------------------------------------------------------
# Gemini 3 thought-signature bypass (v0.10.1, 2026-11-25 census)
# ----------------------------------------------------------------------
# Gemini 3 enforces thought-signature validation on replayed function
# calls: an assistant tool_call sent back without a thought_signature
# is a hard 400 ("Function call is missing a thought_signature in
# functionCall parts"). A router that switches models mid-conversation
# replays tool calls ORIGINATED BY OTHER MODELS, which carry no Google
# signature — so every tool-history turn that landed on the direct
# google/gemini-3.x entries 400'd (112 request_fault attempts in the
# census week, chronic since 2026-11-13; root-caused by a pinned live
# probe that finally surfaced the upstream body). Google's own
# thought-signatures documentation names this exact case —
# functionCall parts "not generated by the API ... when transferring
# history from a model that does not include thought signatures" —
# and documents the bypass value below for it (a last resort that can
# cost some reasoning continuity, against the alternative of a 400).
# On the OpenAI-compatible wire the signature rides on the tool_call
# as extra_content.google.thought_signature.
_THOUGHT_SIGNATURE_BYPASS = "skip_thought_signature_validator"


def _needs_thought_signature_bypass(entry: ModelEntry) -> bool:
    """True only for direct-Google Gemini 3 entries — the upstreams
    that enforce signature validation. Aggregator-fronted Gemini
    (OpenRouter etc.) normalizes this itself and is not touched."""
    return entry.provider == "google" \
        and entry.model.startswith("gemini-3")


def _with_thought_signature_bypass(messages: Any) -> Any:
    """Return `messages` with the documented bypass signature on every
    assistant tool_call that lacks one. A real signature the client
    preserved is never overwritten. Copy-on-write: the client's list
    and dicts are never mutated, so a later fallback attempt to a
    different provider cannot inherit Google metadata."""
    if not isinstance(messages, list):
        return messages
    out: Optional[list] = None
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        tool_calls = msg.get("tool_calls")
        if not isinstance(tool_calls, list):
            continue
        new_calls: Optional[list] = None
        for j, call in enumerate(tool_calls):
            if not isinstance(call, dict):
                continue
            extra = call.get("extra_content")
            google = extra.get("google") if isinstance(extra, dict) \
                else None
            if isinstance(google, dict) and google.get("thought_signature"):
                continue  # a real signature: leave it exactly as sent
            if new_calls is None:
                new_calls = list(tool_calls)
            new_call = dict(call)
            new_extra = dict(extra) if isinstance(extra, dict) else {}
            new_google = dict(google) if isinstance(google, dict) else {}
            new_google["thought_signature"] = _THOUGHT_SIGNATURE_BYPASS
            new_extra["google"] = new_google
            new_call["extra_content"] = new_extra
            new_calls[j] = new_call
        if new_calls is not None:
            if out is None:
                out = list(messages)
            new_msg = dict(msg)
            new_msg["tool_calls"] = new_calls
            out[i] = new_msg
    return out if out is not None else messages


# ----------------------------------------------------------------------
# DeepSeek thinking-mode reasoning_content pad (v0.10.2, 2026-11-27)
# ----------------------------------------------------------------------
# Same family as the Gemini bug above: direct DeepSeek thinking-mode
# entries (deepseek/deepseek-v4-pro) hard-400 when a tool-shaped
# request replays assistant history whose reasoning_content is
# missing — "The `reasoning_content` in the thinking mode must be
# passed back to the API" (attempt_events.error_body, 3x in the 72h
# before 2026-11-27). DeepSeek's Thinking Mode documentation states
# the rule: for requests carrying the `tools` parameter, the
# reasoning_content of ALL previous turns must be passed back — even
# turns that made no tool call — or the API returns 400. A
# model-switching router replays assistant turns originated by other
# models, which carry no DeepSeek reasoning at all, and clients whose
# serialisers drop the extra field lose it for DeepSeek's own turns.
# The established fix shape (the one Hermes itself shipped for this
# error) is a defensive pad: an assistant message lacking a
# reasoning_content carries an empty string, which DeepSeek accepts;
# a real value the client preserved is never overwritten.
def _needs_reasoning_content_pad(entry: ModelEntry) -> bool:
    """True only for direct-DeepSeek reasoning entries — the upstreams
    that enforce the pass-back rule. Aggregator-fronted DeepSeek
    (DeepInfra, OpenRouter) is served by those stacks' own rules and
    is not touched."""
    return entry.provider == "deepseek" and entry.reasoning


def _with_reasoning_content_pad(messages: Any) -> Any:
    """Return `messages` with reasoning_content="" on every assistant
    message that lacks a real one (absent or null). Copy-on-write:
    the client's list and dicts are never mutated, so a later
    fallback attempt to a different provider cannot inherit the pad."""
    if not isinstance(messages, list):
        return messages
    out: Optional[list] = None
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        if isinstance(msg.get("reasoning_content"), str):
            continue  # a real value (even ""): leave it exactly as sent
        if out is None:
            out = list(messages)
        new_msg = dict(msg)
        new_msg["reasoning_content"] = ""
        out[i] = new_msg
    return out if out is not None else messages


def _tool_shaped(body: dict[str, Any]) -> bool:
    """The request carries tools, or its history already contains a
    tool loop (assistant tool calls / tool results). DeepSeek's
    pass-back rule binds on the `tools` parameter; the history shapes
    cover a continuation whose client dropped the tools array but is
    still replaying a tool loop at a thinking entry."""
    if body.get("tools"):
        return True
    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "tool" or msg.get("tool_calls"):
            return True
    return False


# ----------------------------------------------------------------------
# reasoning_effort value shaping (v0.10.3, 2026-11-27 cleanup loop)
# ----------------------------------------------------------------------
# Two premium last resorts reject specific reasoning_effort VALUES
# with hard 400s (captured verbatim in attempt_events.error_body);
# 400 is not in FAILOVER_STATUSES, so a poisoned value fails the
# whole turn when the cascade reaches these entries with nothing
# left behind them. Both remedies are the upstreams' own error text:
# * OpenAI gpt-5.5 + function tools: function tools with a graded
#   reasoning_effort are not supported for gpt-5.5 in
#   /v1/chat/completions; the accepted value on a tool-bearing turn
#   is "none". An omitted field defaults server-side to a graded
#   effort, so the value is SET even when the client sent none.
#   Tool-free turns keep the client's effort untouched.
# * Z.ai glm-5.3 (error 1210): the model always thinks and accepts
#   only low/high/max; a client-sent "none" is rewritten to "low".
#   An absent field stays absent — Z.ai applies its own default.
def _shape_reasoning_effort(entry: ModelEntry, out: dict[str, Any]) -> None:
    """Rewrite a reasoning_effort value this entry's upstream would
    400 on (v0.10.3). Narrow by provider+model; `out` is the
    per-attempt upstream body, so the rewrite cannot leak into a
    fallback attempt to a different provider."""
    if entry.provider == "openai" and entry.model == "gpt-5.5":
        if _tool_shaped(out):
            out["reasoning_effort"] = "none"
    elif entry.provider == "zai" and entry.model == "glm-5.3":
        if out.get("reasoning_effort") == "none":
            out["reasoning_effort"] = "low"


# ----------------------------------------------------------------------
# temperature guard (v0.10.3, 2026-11-27 cleanup loop — third shape)
# ----------------------------------------------------------------------
# premium/gpt-5.5 also rejects a client TEMPERATURE: "Unsupported
# value: 'temperature' does not support 0.2 with this model"
# (attempt_events.error_body, 2026-11-27 19:22 UTC — three n8n L5
# turns died end-to-end when the free pass exhausted on the
# OpenRouter daily cap + Cloudflare neuron wall and the premium step
# then 400'd on the forwarded 0.2). GPT-5-class reasoning models run
# at their default temperature only; omitting the field lets the
# upstream default apply. Narrow by provider+model, like the effort
# shaping above — every other entry keeps the client's temperature.
def _temperature_stripped(entry: ModelEntry) -> bool:
    """True when a client temperature must not reach this entry's
    upstream (v0.10.3): direct-OpenAI gpt-5.5 rejects every
    non-default value. Aggregator-fronted gpt-5.5 is normalized by
    that stack and is not touched."""
    return entry.provider == "openai" and entry.model == "gpt-5.5"


# ----------------------------------------------------------------------
# Upstream error-body capture (v0.10.1, 2026-11-25 census)
# ----------------------------------------------------------------------
# Failed attempts persist a bounded, scrubbed copy of the upstream
# error body (attempt_events.error_body). Before v0.10.1 the body was
# classified in memory and discarded, which left every 400-class
# failure undiagnosable from stored data. The scrub removes
# credential-shaped material before anything is written; the bound
# keeps a hostile or verbose upstream from bloating the ledger.
_ERROR_BODY_MAX = 500
_ERROR_BODY_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(api[_-]?key|authorization)\s*[:=]\s*\"?[^\s\",}]+"),
)


def _scrub_error_body(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    out = text
    for pattern in _ERROR_BODY_SECRET_PATTERNS:
        out = pattern.sub("[redacted]", out)
    out = out.strip()
    if not out:
        return None
    return out[:_ERROR_BODY_MAX]


def _default_max_tokens(body: dict[str, Any]) -> int:
    """The output budget a request gets when neither the client nor
    an internal override states one (v0.8.1, F-09).

    Tool-bearing is read from the request's own shape, the same way
    the handlers read it for selection (``body.get("tools") or []``):
    a non-empty ``tools`` array, or an explicit ``tool_choice``.
    Any explicit tool_choice counts — including "none": the client
    has stated a tool-calling shape for the request, and the raised
    budget is a ceiling that protects the tool-call payloads that
    shape produces; a turn that emits no tool call simply never
    approaches it. Everything else is plain chat and keeps the
    DEFAULT_MAX_TOKENS budget."""
    if body.get("tools") or body.get("tool_choice") is not None:
        return TOOL_DEFAULT_MAX_TOKENS
    return DEFAULT_MAX_TOKENS


# v0.10.5 (Job B, owner go 2026-11-27 8:25 PM MT): the tool-result
# error detector. Pre-v0.10.5 this was a bare substring test for
# '"error"', so a SUCCESS payload such as {"error": null, "data": ...}
# or {"result": "ok", "error": ""} counted as a tool error. That fed
# tool_error_next_turn, the F2 sticky break and (via the route rows)
# the v0.10.2 production tool-error ledger — false positives demoted
# healthy models. The detector now parses JSON when it can and only
# counts an error field that actually carries a value.
_ERROR_FIELD_KEYS = ("error", "errors", "error_message", "errormessage",
                     "exception", "traceback", "stderr_error")
_ERROR_FLAG_KEYS = ("is_error", "iserror")
_SUCCESS_FALSE_KEYS = ("ok", "success", "succeeded")
_ERROR_STATUS_VALUES = {"error", "errored", "failed", "failure", "fail",
                        "exception", "fatal"}
_TEXT_ERROR_PREFIXES = ("error", "traceback (most recent call last)",
                        "exception", "fatal:", "failed:", "failure:")
# A JSON-ish "error" field with a non-empty value, for payloads that are
# not valid JSON as a whole (truncated output, JSON lines, prose + JSON).
_ERROR_FIELD_VALUE_RE = re.compile(
    r'"(?:error|errors|error_message|exception)"\s*:\s*'
    r'(?!null\b|false\b|""|\[\s*\]|\{\s*\}|0\b)\S')
_ZERO_ERRORS_RE = re.compile(
    r"^errors?(?:\s+count)?\s*[:=]\s*(?:0|none|null|false|\[\s*\])\s*(?:$|[,;\n])")
_ERROR_FLAG_TRUE_RE = re.compile(r'"(?:is_error|isError)"\s*:\s*true\b')
_STATUS_ERROR_RE = re.compile(
    r'"status"\s*:\s*"(?:error|errored|failed|failure|fail|exception|fatal)"',
    re.IGNORECASE)


def _value_is_set(value: Any) -> bool:
    """An error field 'carries a value' unless it is null/false/empty/0."""
    if value is None or value is False:
        return False
    if isinstance(value, (str, list, dict, tuple)) and not value:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool) \
            and value == 0:
        return False
    if isinstance(value, str) and value.strip().lower() in (
            "", "none", "null", "false", "0", "ok", "no error"):
        return False
    return True


def _json_obj_has_error(obj: Any, depth: int = 0) -> bool:
    if depth > 2:
        return False
    if isinstance(obj, list):
        # MCP-style content arrays / batched results: any item errors.
        return any(_json_obj_has_error(o, depth + 1) for o in obj[:20])
    if not isinstance(obj, dict):
        return False
    lower = {str(k).lower(): v for k, v in obj.items()}
    for k in _ERROR_FLAG_KEYS:
        if lower.get(k) is True:
            return True
    for k in _ERROR_FIELD_KEYS:
        if k in lower and _value_is_set(lower[k]):
            return True
    for k in _SUCCESS_FALSE_KEYS:
        if k in lower and lower[k] is False:
            return True
    status = lower.get("status")
    if isinstance(status, str) and status.strip().lower() in _ERROR_STATUS_VALUES:
        return True
    # One level of common wrappers.
    for k in ("result", "data", "response", "output", "content"):
        if k in lower and isinstance(lower[k], (dict, list)):
            if _json_obj_has_error(lower[k], depth + 1):
                return True
    return False


def _tool_text_has_error(text: str) -> bool:
    """True when a tool result reports a failure.

    Parsed JSON: an error-ish key with a real value, an is_error/isError
    flag, ok/success == false, or status in an error vocabulary. Plain
    text: a leading Error/Traceback/Exception/Fatal line, or an error
    field with a non-empty value embedded in otherwise unparseable
    JSON. A success payload that merely contains the word "error" (or an
    ``"error": null`` field) is NOT an error."""
    if not text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if stripped[0] in "{[":
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if parsed is not None:
            return _json_obj_has_error(parsed)
    low = stripped.lower()
    if _ZERO_ERRORS_RE.match(low):
        return False
    if low.startswith(_TEXT_ERROR_PREFIXES):
        return True
    if _ERROR_FLAG_TRUE_RE.search(stripped) or _STATUS_ERROR_RE.search(stripped):
        return True
    return bool(_ERROR_FIELD_VALUE_RE.search(low))


def _latest_tool_error(messages: list[dict]) -> bool:
    """True when the tool result(s) the model is about to react to carry
    an error — the trailing run of tool-role messages only.

    F2 needs this narrower signal. ``has_tool_error`` (telemetry) looks at
    the last three messages, so a single tool error stays inside that
    window on the NEXT request too and is counted twice; driving the
    sticky break from it would abandon a model after ONE isolated error
    followed by a clean turn."""
    trailing: list[dict] = []
    for m in reversed(messages):
        if m.get("role") != "tool":
            break
        trailing.append(m)
    return any(_tool_text_has_error(_message_text(m)) for m in trailing)


def _selection_quality(entry: ModelEntry, task_class: str,
                       has_tools: bool) -> int:
    """The quality selection ranks and floors on (v0.9.0, Cycle 1
    aspect F / NEXT plan §2d — the tooling dimension).

    For a tool-bearing request, an entry with a MEASURED tooling score
    is ranked on that score: tool competence is what the turn actually
    exercises, and tonight's incident record (2026-11-13) is three
    production tool-call defects on models that chat/code quality had
    ranked as peers. An entry with NO tooling score is unmeasured, and
    the fallback rule is strict: it ranks on exactly the input it
    ranked on before the dimension existed — quality_for(task_class),
    the request's classified class — so adding the dimension never
    silently re-ranks an unmeasured entry. Non-tool requests are
    untouched. The binary supports_tools gate is unchanged and still
    applies first (build_candidates).

    v0.9.2 (F3, 2026-11-19 routing diagnosis): the measured tooling score
    is a CEILING, not a replacement. The one-shot battery saturates —
    60 of 85 enabled entries scored 5, including a 1.7B model — so
    ranking on it alone made every free model tie and let the fastest
    weak one win. A tool turn now ranks on min(tooling, quality for the
    request's class): the model must be good at tools AND good at the
    task. Unmeasured entries are unchanged (quality_for(task_class))."""
    base = entry.quality_for(task_class)
    if has_tools:
        measured = entry.tooling_quality()
        if measured is not None:
            return min(measured, base)
    return base


def _held_out_reason(entry: ModelEntry, task_class: str,
                     has_tools: bool,
                     tool_flagged: set) -> Optional[str]:
    """Quality-first hold-out (v0.11.0): why this FREE entry is held
    into the tail on a tool-bearing turn, or None.

    Two grounds, flagged first (it is the measured-production signal):
    the entry is flagged by the production tool-error tracker
    (``tool_error_rate_excluded``), or its selection quality is below
    TOOL_FREE_FLOOR (``free_quality_floor``). Paid/premium entries are
    never held by this rule (flagged paid keeps the v0.10.2 within-tier
    demotion), and non-tool turns hold nothing. Selection
    (build_candidates), the sticky guard and the governor narrowing
    all consult this one predicate so they cannot drift apart."""
    if not has_tools or entry.lane not in FREE_LANES:
        return None
    if entry.id in tool_flagged:
        return "tool_error_rate_excluded"
    if _selection_quality(entry, task_class, True) < TOOL_FREE_FLOOR:
        return "free_quality_floor"
    return None


# v0.15.3 (owner order 2026-12-22): tool-bearing large-context floor.
# Evidence Dec 20-22: every 8192-token cap-out serve had >60k input
# tokens; the Dec 22 loop ran 135k input on deepinfra/gemma-4-26b-a4b-it
# (long-context quality 4, code 3, no measured tooling) because the
# turn classified long-context, not code. Hermes input p50 was ~70k.
# Threshold 32,768 sits below every observed cap-out and below the
# Hermes median tool context, above n8n shapes (p90 ~1.9k, whose
# length_no_content class is small-output-budget, handled by retry/
# escalation). Floor 4 on the MINIMUM of task/code/long-context (and
# measured tooling when present): a model must be competent at the
# work, not only at holding the context. Binds in every lane; relaxes
# only at the cascade's documented last-resort rungs (quality-relaxed
# and sensitivity-excluded-at-floor-1), never dead-ends.
TOOL_CONTEXT_FLOOR_TOKENS = 32768
TOOL_CONTEXT_QUALITY_FLOOR = 4
TOOL_CONTEXT_FLOOR_REASON = "tool_context_quality_floor"


def _tool_context_quality(entry: ModelEntry, task_class: str) -> int:
    values = [entry.quality_for(task_class), entry.quality_for("code"),
              entry.quality_for("long-context")]
    measured = entry.tooling_quality()
    if measured is not None:
        values.append(measured)
    return min(values)


def _scope_burn_key(failure: Any) -> Optional[tuple]:
    """The request-local scope a classified failure burns (v0.11.0
    scope breaker), or None. Only pool- and account-shaped failures
    burn: model-scope failures are one model's problem and request-
    scope failures are the request's own fault. Transport failures
    classify model-scope, so they burn nothing."""
    if failure is None:
        return None
    if failure.scope in ("pool", "account"):
        return (failure.scope, failure.target)
    return None


def _burned_target(entry: ModelEntry, burned: set) -> Optional[str]:
    """The burn target if this entry sits in a burned scope, else
    None. Pool scope matches on the entry's pool id; account scope on
    its provider (classify_failure's account target IS the provider)."""
    if not burned:
        return None
    pool_id = pool_for(entry).id
    if ("pool", pool_id) in burned:
        return pool_id
    if ("account", entry.provider) in burned:
        return entry.provider
    return None


FAILOVER_STATUSES = {401, 403, 408, 413, 429, 500, 502, 503, 504}
# v0.10.5 (Job B, owner go 2026-11-27): fallback-depth cap. A turn makes
# at most this many upstream calls across the free-first pass, the
# same-model length retry, validation escalation and the paid spillway.
# When a spillway may still engage, the first pass stops early enough to
# leave SPILLWAY_RESERVED_ATTEMPTS for it, so the cap never converts a
# servable turn into a 429 just because the free pools are congested.
MAX_UPSTREAM_ATTEMPTS = 6
SPILLWAY_RESERVED_ATTEMPTS = 2
# v0.15.2 never-dead-end cascade (owner ruling 2026-12-16: "once
# we're out of free models, we switch to cheap etc — and regardless
# of price we make sure that we're using an appropriate model for
# the right context to get job done"). Premium is the last in-policy
# rung for EVERY client (hermes included): it sits in the spillway
# list after this many paid attempts, instead of being stripped on
# congestion as v0.10.5 had it. Cheap still goes first; premium
# only serves when free and cheap cannot. Remaining paid entries
# stay in the tail behind premium. The depth budget grants one
# final-rung extension attempt so premium (or the sensitivity-
# excluded rung) stays reachable when the cap would otherwise cut
# the cascade one step short of it.
PAID_ATTEMPTS_BEFORE_PREMIUM = 2
PREMIUM_LAST_RESORT_REASON = "premium_last_resort"
QUALITY_RELAXED_REASON = "quality_floor_relaxed_last_resort"
SENSITIVE_EXCLUDED_LAST_RESORT_REASON = "sensitive_excluded_last_resort"
DEPTH_CAP_REASON = "fallback_depth_cap"
PREMIUM_NOT_REQUIRED_REASON = "premium_not_required_congestion"
# Escalation reason recorded on every turn the paid spillway serves
# (v0.5.5 free-first / paid-spillway waterfall, owner ruling 2026-11-07).
SPILLWAY_REASON = "free_exhausted_paid_fallthrough"
# v0.11.0 quality-first routing (owner directive 2026-11-28: "best free
# model for the task, next best cheap, then best premium — don't make
# it unusable trying to just use free models"). This narrows the
# 2026-11-12 rule "expend ALL free tiers before paid" to "expend all
# QUALIFIED free tiers before paid" for tool-bearing turns, and bounds
# the free walk for all turns. Design + measurements:
# docs/../hidden design note quality-first-routing-design-2026-11-28.
# A free entry whose selection quality (min(tooling, class)) is below
# this floor is held out of a tool turn's free pass into a tail behind
# the paid lane — never removed, still reachable at exhaustion and by
# pin. 4 is the lowest value that excludes every measured-bad free
# actor (openrouter/free-router is 3 in every class) while keeping a
# real free bench in every task class.
TOOL_FREE_FLOOR = 4
# After this many failed free-lane attempts in one request, the walk
# steps up to the paid lane instead of walking the rest of the free
# bench (stepped-over free entries stay as fallback behind the paid
# segment). Replay on Nov 25–27 traffic: bound 3 captures nearly all
# of the cascade-latency benefit at ~$0.030/day.
FREE_ATTEMPT_LIMIT = 3
# Escalation reason recorded when the free-attempt limit (not
# exhaustion) moved the turn to a paid serve — deliberately distinct
# from SPILLWAY_REASON so the soak can measure the new path.
STEPUP_REASON = "free_attempt_limit_paid_stepup"
DEFAULT_MAX_TOKENS = 2048          # spec: max_tokens clamp, 2048 default
# v0.8.1 (F-09; protocol §7): the 2048 default binds every client that
# omits max_tokens — and Hermes omits it on every turn. The victims
# were tool calls: a write_file body is a single tool-call payload,
# and tool payloads are the longest outputs those clients produce, so
# the default truncated tool calls mid-stream (finish=length at
# exactly 2048) while plain chat never noticed. A tool-bearing
# request that omits max_tokens therefore defaults to the raised
# budget below. Plain chat keeps 2048: free-lane cost discipline is
# preserved where outputs are naturally short, and the budget is a
# ceiling, not a target — a turn that generates less is unaffected.
# (Raising DEFAULT_MAX_TOKENS globally was considered and rejected
# in the §7 fix proposal: it would lengthen every free-lane
# generation, runaway ones included.)
TOOL_DEFAULT_MAX_TOKENS = 8192
# v0.8.2 (F-11) stream resilience bounds. The upstream client carries
# one flat httpx read timeout (120 s): a stream that stalls mid-answer
# hangs for the full two minutes before the transport gives up, and
# the client-visible turn dies with it (2026-11-13: three consecutive
# exec-ops 502s at 121–152 s upstream latency). Streaming calls get
# two tighter, purpose-shaped bounds instead: how long the upstream
# may take to produce its FIRST line, and how long it may go silent
# BETWEEN lines once flowing. Both are enforced around the stream
# iterator, so the ADD-06 commit guard sees them exactly like a
# transport drop. Defaults are generous against every healthy lane's
# observed time-to-first-chunk (seconds, incl. queued free tiers) and
# exist to catch a wedged stream, not to discipline slow models.
STREAM_FIRST_CHUNK_TIMEOUT_S = 45.0
STREAM_STALL_TIMEOUT_S = 60.0
# v0.8.2 (F-11) entry cooldown after a streaming abort: the attempt
# ledger recorded failures in v0.8.0 but selection never read them
# (J-2 observe-only), so a client's automatic retry — a new request —
# re-picked the same stalling entry and aborted again. A stream abort
# now cools the entry for this long; selection and sticky reuse skip
# it (reason "cooldown_stream_abort") unless it is the only candidate.
# Bounded and self-healing by construction: an expiry timestamp in
# the quota store, no manual reset, no permanent state.
STREAM_ABORT_COOLDOWN_S = 600.0
# v0.12.0 (issue #35) upstream hang cutoff. The cascade failed over on
# ERRORS but not on SILENCE: a free upstream that accepts a request
# and produces nothing held the turn until the transport's flat 120 s
# read timeout — or longer, when it dribbled just enough to keep the
# read alive (ledger 2026-12-01: single Hermes calls at upstream_ms
# 303,779 / 302,611 / 302,476-for-4-tokens; Hermes' own
# stale-provider watchdog at ~240-300 s was the only backstop). The
# TTFT (time-to-first-token) cutoff bounds the wait for the FIRST
# token on both paths. Streaming: it governs the whole pre-first-line
# wait — response headers AND the first line (a wedged upstream sends
# neither; an unbounded stream entry alone held a turn for the flat
# 120 s in the scratch acceptance run) — with effective bound
# min(this, the v0.8.2 first-chunk bound), so the older knob can only
# tighten it — while the inter-chunk stall bound is unchanged.
# Non-streaming: there are no observable
# first bytes short of the full body on this call path, so the
# cutoff bounds the whole response wait. A cutoff expiry aborts the
# attempt and fails over in the existing selection order (the same
# jump a 429 gets, extended to hangs); the attempt is ledgered as
# failure class ``upstream_hang`` (pools.classify_hang) with the
# cutoff and elapsed ms, and fed to the demotion tracker the way a
# model-scope congested failure is. Default 40 s: inside the issue's
# 30-45 s band, far above every healthy lane's observed
# time-to-first-token (seconds, incl. queued free tiers), far below
# the 240-300 s client watchdog it replaces as the first responder.
TTFT_CUTOFF_S = 40.0
# v0.13.0 (issue #35 follow-up) slow-response (dribble) cutoff. The
# TTFT cutoff bounds the wait for the first token, but production on
# 2026-12-01 showed the complementary shape: an upstream that sends
# its first token promptly, then generates at a crawl — lines every
# <60 s, so neither the TTFT cutoff nor the v0.8.2 inter-chunk stall
# bound ever fires — holding a turn for minutes and landing as a
# clean 200 (ledger: groq/gpt-oss-120b upstream_ms 305,503;
# unorouter/gemini-3.5-flash-lite 415,531 ms for 116 output tokens;
# Hermes p90 upstream latency 303 s across the window). Once a
# streaming attempt is older than SLOW_RESPONSE_BUDGET_S, its
# sustained generation rate (estimated tokens produced since the
# first progress-bearing chunk, chars/4 — the same estimate the
# stream finalize uses) is judged on every received line: below
# SLOW_RESPONSE_MIN_RATE_TPS the attempt is aborted and classified
# ``upstream_slow`` (pools.classify_slow), failing over pre-commit
# (the tool path is buffered to completion, so it always can) and
# taking the ADD-06 post-commit abort shape on the text path, like
# every stream bound. A rate floor — not a total-elapsed cap — is
# the discriminator: a long generation at a healthy rate (a full
# 8192-token tool call at 20 tok/s runs ~410 s) is never cut, while
# the observed dribbles ran at 5.2 and 0.28 tok/s. Defaults: 120 s
# budget (far above every healthy lane's full-response time for
# chat-class turns) and 8 tok/s (roughly a third of the slowest
# healthy free model's observed sustained rate; the dribbles sat
# well under it). Streaming only: the non-streaming wait is already
# bounded end-to-end by the TTFT cutoff, so no dribble exists there.
SLOW_RESPONSE_BUDGET_S = 120.0
SLOW_RESPONSE_MIN_RATE_TPS = 8.0
MIN_OUTPUT_TOKENS = 64             # reserve used by the context-fit check
TOKEN_ESTIMATE_FACTOR = 1.05       # carried from v0.3 (o200k_base x1.05)

# ----------------------------------------------------------------------
# token estimation (tiktoken o200k_base, as v0.3; heuristic fallback)
# ----------------------------------------------------------------------
_ENCODING = None


def _encode_len(text: str) -> int:
    global _ENCODING
    try:
        import tiktoken
        if _ENCODING is None:
            _ENCODING = tiktoken.get_encoding("o200k_base")
        return len(_ENCODING.encode(text))
    except Exception:
        return max(1, len(text) // 4)


def estimate_input_tokens(body: dict[str, Any]) -> int:
    total = 0
    for msg in body.get("messages") or []:
        content = msg.get("content")
        if isinstance(content, str):
            total += _encode_len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    total += _encode_len(part["text"])
        for call in (msg.get("tool_calls") or []):
            fn = (call or {}).get("function") or {}
            total += _encode_len(str(fn.get("arguments") or ""))
        total += 4  # per-message framing overhead
    if body.get("tools"):
        total += _encode_len(json.dumps(body["tools"]))
    return int(total * TOKEN_ESTIMATE_FACTOR) + 1


# ----------------------------------------------------------------------
# configuration
# ----------------------------------------------------------------------
@dataclass
class GatewayConfig:
    state_dir: Path = Path(os.environ.get("SOVEREIGN_STATE_DIR", "./state"))
    registry_path: Optional[Path] = None      # default: state/registry.json or bundled
    clients_path: Optional[Path] = None       # default: state/clients.json
    registry_watch_seconds: float = 15.0
    sidecar_url: Optional[str] = os.environ.get("SOVEREIGN_SIDECAR_URL") or None
    # Sensitivity scan: Phase 0 log-only trial is available via this flag;
    # default False = matches change routing (post-Phase-0 behaviour).
    sensitivity_log_only: bool = os.environ.get("SOVEREIGN_SENSITIVITY_LOG_ONLY") == "1"
    # v0.10.10 PII detectors (SSN, payment card). v0.10.11: default ON
    # (owner go 2026-11-28 1:40 AM MT) — a match makes the turn
    # data_class=sensitive (public lanes refused). "0" = the v0.10.10
    # log-only mode (``pii_log_only:<names>`` route signal, no routing
    # change). See sensitivity.py.
    pii_detectors: bool = field(default_factory=lambda: os.environ.get(
        "SOVEREIGN_PII_DETECTORS", "1").strip() != "0")
    emergency_enabled: bool = os.environ.get("SOVEREIGN_EMERGENCY_SWITCH") == "1"
    emergency_daily_usd: float = float(os.environ.get("SOVEREIGN_EMERGENCY_DAILY_USD", "25"))
    # v0.5.7 (owner ruling 2026-11-09): warn-only emergency — alert at
    # the daily level, NEVER switch the paid lanes off.
    emergency_warn_only: bool = os.environ.get("SOVEREIGN_EMERGENCY_WARN_ONLY") == "1"
    # v0.8.2 (F-11) stream resilience knobs; defaults from the module
    # constants above, overridable via the SOVEREIGN_ env pattern.
    stream_first_chunk_timeout_s: float = float(
        os.environ.get("SOVEREIGN_STREAM_FIRST_CHUNK_TIMEOUT_S",
                       STREAM_FIRST_CHUNK_TIMEOUT_S))
    stream_stall_timeout_s: float = float(
        os.environ.get("SOVEREIGN_STREAM_STALL_TIMEOUT_S",
                       STREAM_STALL_TIMEOUT_S))
    stream_abort_cooldown_s: float = float(
        os.environ.get("SOVEREIGN_STREAM_ABORT_COOLDOWN_S",
                       STREAM_ABORT_COOLDOWN_S))
    # v0.12.0 (issue #35): time-to-first-token cutoff on both the
    # streaming and non-streaming upstream paths.
    ttft_cutoff_s: float = float(
        os.environ.get("SOVEREIGN_TTFT_CUTOFF_S", TTFT_CUTOFF_S))
    # v0.13.0 (issue #35 follow-up): slow-response (dribble) cutoff
    # on the streaming path — attempt-age budget after which the
    # sustained generation rate is judged against the floor.
    slow_response_budget_s: float = float(
        os.environ.get("SOVEREIGN_SLOW_RESPONSE_BUDGET_S",
                       SLOW_RESPONSE_BUDGET_S))
    slow_response_min_rate_tps: float = float(
        os.environ.get("SOVEREIGN_SLOW_RESPONSE_MIN_RATE_TPS",
                       SLOW_RESPONSE_MIN_RATE_TPS))
    # v0.10.5 (Job B): hard cap on upstream attempts per turn (all
    # passes together; the 72h census to 2026-11-27 saw depths of 21).
    max_upstream_attempts: int = int(
        os.environ.get("SOVEREIGN_MAX_UPSTREAM_ATTEMPTS",
                       MAX_UPSTREAM_ATTEMPTS))
    # v0.10.6 (Job C): per-class tiered ranking in SHADOW mode — logs
    # what the free > cheap > premium policy would pick next to the live
    # pick on every route row (``tier_shadow``). Never changes routing.
    # SOVEREIGN_TIER_SHADOW=0 turns the logging off.
    tier_shadow: bool = os.environ.get("SOVEREIGN_TIER_SHADOW", "1") != "0"
    # v0.15.0 (J-2): entries resting after errors go to the back of the
    # queue. SOVEREIGN_BREAKER_ENFORCE=0 returns to observe-only.
    breaker_enforce: bool = field(default_factory=lambda: os.environ.get(
        "SOVEREIGN_BREAKER_ENFORCE", "1") != "0")
    provider_keys: dict[str, str] = field(default_factory=dict)  # tests/dev injection

    def resolved_registry_path(self) -> Path:
        if self.registry_path:
            return self.registry_path
        if configured := os.environ.get("SOVEREIGN_REGISTRY_PATH"):
            return Path(configured)
        candidate = self.state_dir / "registry.json"
        return candidate if candidate.exists() else Path(__file__).with_name("registry.json")

    def resolved_clients_path(self) -> Path:
        if self.clients_path:
            return self.clients_path
        return self.state_dir / "clients.json"

    def load_provider_keys(self) -> dict[str, str]:
        """Read keys/<provider>.key (mode-600) from the state dir, once.
        Env <PROVIDER>_API_KEY is a local-dev convenience only."""
        keys = dict(self.provider_keys)
        key_dir = self.state_dir / "keys"
        if key_dir.is_dir():
            for f in key_dir.iterdir():
                if f.suffix == ".key" and f.is_file():
                    keys.setdefault(f.stem, f.read_text(encoding="utf-8").strip())
        for provider in ("groq", "openrouter", "deepinfra", "ollama", "openai", "anthropic"):
            env_val = os.environ.get(f"{provider.upper()}_API_KEY")
            if env_val and provider not in keys:
                keys[provider] = env_val
        return keys


# ----------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------
def _err(status: int, message: str, code: str,
         extra: Optional[dict[str, Any]] = None,
         headers: Optional[dict[str, str]] = None) -> JSONResponse:
    payload: dict[str, Any] = {"error": {"message": message, "type": code, "code": code}}
    if extra:
        payload["detail"] = extra
    return JSONResponse(payload, status_code=status, headers=headers or {})


_VALID_ROLES = frozenset({"system", "developer", "user", "assistant", "tool", "function"})
_REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})
_NUMERIC_FIELDS = ("temperature", "top_p", "presence_penalty", "frequency_penalty")
_SURROGATE_RE = re.compile("[\ud800-\udfff]")


def _scrub_surrogates(value: Any) -> Any:
    if isinstance(value, str):
        return _SURROGATE_RE.sub("\ufffd", value) if _SURROGATE_RE.search(value) else value
    if isinstance(value, list):
        return [_scrub_surrogates(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_surrogates(v) for k, v in value.items()}
    return value


def _normalize_chat_body(body: dict[str, Any]) -> Optional[JSONResponse]:
    """v0.10.9 (ROUTER-STRESS-20261128): reject malformed shapes with a
    400 instead of letting them crash the handler into a bare 500.

    Found by the 2026-11-28 stress matrix: a non-object ``messages`` item
    (``["hi"]``, ``[null]``) raised AttributeError, a non-numeric
    ``max_tokens`` raised ValueError, and a negative ``max_tokens`` gave a
    negative cost estimate that made a PAID model look cheaper than every
    free one. Normalises in place: ``max_tokens``/``max_completion_tokens``
    become positive ints, ``stream`` becomes a real bool (the string
    "false" used to mean streaming on). Returns an error response or None.
    """
    for i, m in enumerate(body["messages"]):
        if not isinstance(m, dict):
            return _err(400, f"messages[{i}] must be an object", "invalid_request")
        role = m.get("role")
        if role not in _VALID_ROLES:
            return _err(400, f"messages[{i}].role must be one of "
                             f"{sorted(_VALID_ROLES)}", "invalid_request")
        content = m.get("content")
        if content is None:
            if role in ("user", "system", "developer"):
                return _err(400, f"messages[{i}].content is required for role "
                                 f"{role}", "invalid_request")
        elif isinstance(content, list):
            if not all(isinstance(part, dict) for part in content):
                return _err(400, f"messages[{i}].content parts must be objects",
                            "invalid_request")
        elif not isinstance(content, str):
            return _err(400, f"messages[{i}].content must be a string, a list "
                             "of parts, or null", "invalid_request")
    # Sampling knobs: a wrong type here 400s at EVERY upstream, and the
    # failover used to walk the whole fleet — paid spillway and even the
    # premium last resort (whose temperature guard strips the field) —
    # before answering. Reject once, here, for free.
    for field in _NUMERIC_FIELDS:
        v = body.get(field)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            return _err(400, f"{field} must be a number", "invalid_request")
    tools = body.get("tools")
    if tools is not None:
        if not isinstance(tools, list) or not all(
                isinstance(t, dict) and isinstance(t.get("function"), dict)
                and isinstance(t["function"].get("name"), str)
                for t in tools):
            return _err(400, "tools must be a list of {type: function, function: "
                             "{name, ...}} objects", "invalid_request")
    rf = body.get("response_format")
    if rf is not None and not isinstance(rf, dict):
        return _err(400, "response_format must be an object", "invalid_request")
    # reasoning_effort: an unknown value ("bogus", 7) 400s at most
    # upstreams and walked the failover onto paid (live 2026-11-28:
    # "bogus" was served by mistral/ministral-8b). The field is a hint,
    # not a contract, so an unknown value is dropped (provider default)
    # rather than refused; known values are case-normalised.
    if "reasoning_effort" in body:
        effort = body["reasoning_effort"]
        norm = effort.strip().lower() if isinstance(effort, str) else None
        if norm in _REASONING_EFFORTS:
            body["reasoning_effort"] = norm
        else:
            body.pop("reasoning_effort")
    # A lone UTF-16 surrogate ("\\ud800" in the JSON) is legal JSON but
    # not encodable UTF-8: it crashed the sticky hash and every upstream
    # call (httpx encodes UTF-8). Replace with U+FFFD, as browsers do.
    body["messages"] = _scrub_surrogates(body["messages"])
    for field in ("max_tokens", "max_completion_tokens"):
        if field not in body or body[field] is None:
            continue
        v = body[field]
        try:
            if isinstance(v, bool):
                raise ValueError
            n = int(v) if isinstance(v, (int, float)) else int(str(v).strip())
        except (TypeError, ValueError, OverflowError):
            return _err(400, f"{field} must be a positive integer", "invalid_request")
        if n < 1:
            return _err(400, f"{field} must be a positive integer", "invalid_request")
        body[field] = n
    if "stream" in body and not isinstance(body["stream"], bool):
        sv = body["stream"]
        body["stream"] = sv.strip().lower() == "true" if isinstance(sv, str) else bool(sv)
    return None


def _message_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p["text"] for p in content
                         if isinstance(p, dict) and p.get("type", "text") == "text"
                         and isinstance(p.get("text"), str))
    return ""


def _has_images(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image"):
                    return True
    return False


def _route_headers(entry: ModelEntry, level: int, task_class: str,
                   cost_estimate: float, escalated: bool) -> dict[str, str]:
    return {
        "X-Sovereign-Model": entry.id,
        "X-Sovereign-Level": str(level),
        "X-Sovereign-Task": task_class,
        "X-Sovereign-Lane": entry.lane,
        "X-Sovereign-Cost-Estimate": f"{cost_estimate:.6f}",
        "X-Sovereign-Escalated": "true" if escalated else "false",
    }


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _cached_tokens_from_usage(usage: dict[str, Any]) -> int:
    """Cached-input token count from an upstream usage object, across
    the shapes the fleet's providers actually return (v0.8.3 — the
    true-cost ledger fix; before it, only the first two shapes were
    read and only on the non-streaming path, so route rows carried
    cached_tokens=0 on cache-served turns and every cache-heavy turn
    was priced as a full-price miss):

      * OpenAI-style: ``prompt_tokens_details.cached_tokens`` —
        OpenAI, OpenRouter-normalised, Groq, DeepInfra, SiliconFlow,
        Novita, Z.ai (the OpenAI-compatible majority).
      * DeepSeek: ``prompt_cache_hit_tokens`` (its complement,
        ``prompt_cache_miss_tokens``, sums with it to prompt_tokens;
        the hit count is the cached count).
      * Anthropic-style: ``cache_read_input_tokens`` (Anthropic models
        reached via aggregators; see _usage_counts for the native
        shape, where input_tokens excludes cache reads).
      * Google: ``cachedContentTokenCount`` — inside a nested
        ``usageMetadata`` object or at the usage level (Gemini-native
        shape flowing through a pass-through).

    Aggregators sometimes report the same cached tokens under two of
    these names at once (e.g. OpenRouter sets both the OpenAI details
    field and the Anthropic field for Claude routes), so the MAX of
    the recognised fields is the count — never their sum. Absent or
    unrecognised usage -> 0, exactly the pre-v0.8.3 behaviour; a
    malformed usage object must never break a response.
    """
    if not isinstance(usage, dict):
        return 0
    candidates: list[int] = []
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict):
        candidates.append(_as_int(details.get("cached_tokens")))
    candidates.append(_as_int(usage.get("prompt_cache_hit_tokens")))
    candidates.append(_as_int(usage.get("cache_read_input_tokens")))
    meta = usage.get("usageMetadata")
    if isinstance(meta, dict):
        candidates.append(_as_int(meta.get("cachedContentTokenCount")))
    candidates.append(_as_int(usage.get("cachedContentTokenCount")))
    return max(candidates, default=0)


def _usage_counts(usage: Any, est_input: int) -> tuple[int, int, int]:
    """(input, output, cached) token counts from a usage object in any
    supported shape. ``cached`` is always a subset of ``input`` in the
    returned triple — the invariant estimate_cost prices against:

      * OpenAI/DeepSeek shapes: prompt_tokens already includes the
        cached count.
      * Google native shape (usageMetadata): promptTokenCount
        includes cachedContentTokenCount.
      * Anthropic native shape: input_tokens EXCLUDES cache reads, so
        reads (and cache creations, which the registry prices as
        fresh input — it carries no cache-write rate) are folded
        into the input total to restore the subset invariant.
    """
    if not isinstance(usage, dict):
        return est_input, 0, 0
    meta = usage.get("usageMetadata")
    if not isinstance(meta, dict):
        meta = {}
    cached = _cached_tokens_from_usage(usage)
    in_tok = _as_int(usage.get("prompt_tokens")) \
        or _as_int(usage.get("promptTokenCount")) \
        or _as_int(meta.get("promptTokenCount"))
    if not in_tok:
        native_in = _as_int(usage.get("input_tokens"))
        if native_in:
            in_tok = native_in + cached \
                + _as_int(usage.get("cache_creation_input_tokens"))
        else:
            in_tok = est_input
    out_tok = _as_int(usage.get("completion_tokens")) \
        or _as_int(usage.get("candidatesTokenCount")) \
        or _as_int(meta.get("candidatesTokenCount")) \
        or _as_int(usage.get("output_tokens"))
    if in_tok:
        cached = min(cached, in_tok)
    return in_tok, out_tok, cached


def _usage_from_response(resp: dict[str, Any], est_input: int,
                         entry: ModelEntry) -> tuple[int, int, int, float]:
    usage = resp.get("usage") or resp.get("usageMetadata") or {}
    in_tok, out_tok, cached = _usage_counts(usage, est_input)
    if out_tok == 0:
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        if isinstance(msg.get("content"), str):
            out_tok = _encode_len(msg["content"])
    return in_tok, out_tok, cached, entry.estimate_cost(in_tok, out_tok, cached)


def _attempt_usage_extras(
        usage: Any) -> tuple[Optional[float], Optional[int]]:
    """(provider_cost_usd, reasoning_tokens) an upstream reported for
    one attempt — the borrowed per-attempt contract (LiteLLM hook
    shape, 2026-11-24; J-3(i) / R3 telemetry).

    Provider-reported cost is honoured ONLY where the upstream sends
    it in the usage object (OpenRouter's ``cost`` field is the live
    example); it is captured verbatim for the ledger and NEVER used
    to reprice the turn — the registry-priced estimate stays the
    cost of record. Reasoning tokens come from the OpenAI/DeepSeek
    ``completion_tokens_details.reasoning_tokens`` shape. Absent or
    malformed usage yields (None, None): a missing report is a NULL
    in the ledger, never a zero and never an error.
    """
    if not isinstance(usage, dict):
        return None, None
    cost: Optional[float] = None
    raw_cost = usage.get("cost")
    if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool):
        cost = float(raw_cost)
    reasoning: Optional[int] = None
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict):
        reasoning = _as_int(details.get("reasoning_tokens")) or None
    return cost, reasoning


# ----------------------------------------------------------------------
# Model-set resolution + intra-set failover (v0.16.0, Leaf 02)
# ----------------------------------------------------------------------
# Built-in sovereign model sets. Selection policy:
#   free_first  – free lanes first, then paid by cost
#   quality_first – quality descending, then cost
#   premium_only  – premium lane only, cost ascending
_SOVEREIGN_SETS: dict[str, str] = {
    "sovereign/cheap": "free_first",
    "sovereign/strong": "quality_first",
    "sovereign/premium": "premium_only",
}

# Alias-to-set mapping: existing model aliases map onto built-in sets
# so they keep working unchanged alongside sovereign/* model strings.
ALIAS_TO_SET: dict[str, str] = {
    "auto": "sovereign/strong",
    "cheap": "sovereign/cheap",
    "strong": "sovereign/strong",
    "premium": "sovereign/premium",
    "code": "sovereign/strong",
    "long": "sovereign/cheap",
}


def _set_members(set_name: str,
                 registry: "Registry") -> list["ModelEntry"]:
    """Registry entries belonging to a given sovereign set.
    Raises KeyError for unknown set names."""
    policy = _SOVEREIGN_SETS.get(set_name)
    if policy is None:
        raise KeyError(f"Unknown sovereign set: {set_name!r}")
    if set_name == "sovereign/premium":
        return [e for e in registry.entries if e.lane == "premium"]
    # cheap and strong: all non-premium lanes
    return [e for e in registry.entries if e.lane != "premium"]


def _default_registry() -> "Registry":
    """Load registry from the bundled json file (standalone use)."""
    from registry import load_registry
    p = Path(__file__).with_name("registry.json")
    return load_registry(p)


def _capable(entry: "ModelEntry", capability: str) -> bool:
    """True when an entry can serve the requested capability.
    Since Leaf 01 (capabilities list) is not yet merged, we proxy
    via quality_for: an entry with quality_for(capability) >= 1
    is considered capable. Unknown/absent capabilities return True
    (default-permissive until Leaf 01 adds explicit lists)."""
    # If entry had a .capabilities list (Leaf 01), check membership.
    # Fallback: quality is a proxy.
    if hasattr(entry, "capabilities") and entry.capabilities:
        return capability in entry.capabilities
    return entry.quality_for(capability) >= 1


def _set_order_key(entry: "ModelEntry", policy: str,
                   capability: str, has_tools: bool,
                   est_tokens: int, max_tokens: int) -> tuple:
    """Sort key for a member within its set."""
    cost = entry.estimate_cost(est_tokens, max_tokens // 2)
    quality = -entry.quality_for(capability)
    if has_tools:
        measured = entry.tooling_quality()
        if measured is not None:
            quality = -min(measured, entry.quality_for(capability))
    latency = entry.latency_p50_ms or 99_999
    if policy == "free_first":
        # free lanes before paid, then cost
        free_rank = 0 if entry.lane in FREE_LANES else 1
        # Within each tier: quality desc, then cost, then latency
        return (free_rank, quality, cost, latency)
    if policy == "quality_first":
        return (quality, cost, latency)
    # premium_only: cost ascending
    return (cost, quality, latency)


def _apply_set_filters(
    members: list["ModelEntry"],
    client_policy: "ClientPolicy | None",
    capability: str,
    data_class: str,
) -> list["ModelEntry"]:
    """Apply client lanes, premium gate, and sensitive clearance
    to a list of set members. Does NOT reorder — only filters."""
    out: list["ModelEntry"] = []
    for e in members:
        if not _capable(e, capability):
            continue
        if client_policy is not None:
            if not client_policy.lane_allowed(e.lane):
                continue
            if e.lane == "premium" and not client_policy.premium_allowed:
                continue
            if not client_policy.model_allowed(e.id):
                continue
        # Sensitive clearance (owner ruling: sets never relax policy)
        if data_class == "sensitive":
            if e.spillway_sensitive_excluded:
                continue
            if e.lane == "public-only-free":
                continue
            if client_policy is not None:
                cleared = e.sensitive_cleared or \
                    e.provider in client_policy.sensitive_cleared_providers
                if not cleared and e.lane != "private-free":
                    continue
        out.append(e)
    return out


def resolve_model_set(
    set_name: str,
    capability: str = "chat",
    *,
    client_policy: "ClientPolicy | None" = None,
    data_class: str = "internal",
    registry: "Registry | None" = None,
    est_tokens: int = 256,
    max_tokens: int = 2048,
    has_tools: bool = False,
) -> list["ModelEntry"]:
    """Resolve a sovereign/* model string to an ordered candidate list.

    Filters by:
      - capability (default ``chat``; override with X-Sovereign-Capability)
      - client lane permissions
      - premium gate (premium lane requires premium_allowed)
      - sensitive clearance (sets never relax the sensitive wall)

    Returns entries ordered by the set's selection policy.
    Unknown set name raises KeyError.
    """
    if registry is None:
        reg = _default_registry()
    else:
        reg = registry
    policy = _SOVEREIGN_SETS.get(set_name)
    if policy is None:
        raise KeyError(f"Unknown sovereign set: {set_name!r}")
    members = _set_members(set_name, reg)
    filtered = _apply_set_filters(members, client_policy, capability, data_class)
    # Rule-12 never-dead-end cascade binds inside set: the set's
    # own filters already applied; no relaxed pass is made here
    # (unlike the spillway which re-runs with relaxed walls).
    filtered.sort(key=lambda e: _set_order_key(e, policy, capability,
                                                has_tools, est_tokens,
                                                max_tokens))
    return filtered


def set_failover(
    failure_type: str,
    current_id: str,
    candidates: list["ModelEntry"],
    *,
    capability: str = "chat",
    client_policy: "ClientPolicy | None" = None,
    skipped: list[dict[str, str]] | None = None,
) -> "ModelEntry | None":
    """Intra-set failover: advance within candidates on
    upstream_hang/upstream_slow/429.

    Records ``set_failover:<from>-><to>`` on the skipped list.
    Returns the next candidate, or None when the set is exhausted
    (the caller then escalates cross-set).
    """
    if failure_type not in ("upstream_hang", "upstream_slow", "429"):
        return None
    # Find the current entry
    current_pos = -1
    for i, c in enumerate(candidates):
        if c.id == current_id:
            current_pos = i
            break
    if current_pos < 0:
        return None
    # Advance to the next candidate
    for pos in range(current_pos + 1, len(candidates)):
        nxt = candidates[pos]
        if skipped is not None:
            skipped.append({
                "model": current_id,
                "reason": f"set_failover:{current_id}->{nxt.id}",
            })
        return nxt
    return None  # set exhausted


def shadow_resolve(
    model_string: str,
    capability: str = "chat",
    *,
    registry: "Registry | None" = None,
    client_policy: "ClientPolicy | None" = None,
    data_class: str = "internal",
    has_tools: bool = False,
) -> list["ModelEntry"]:
    """Resolve a model string for /v1/shadow.

    Mirrors ``resolve_model_set`` exactly for sovereign/* strings,
    including intra-set ordering. For non-sovereign strings this
    just returns the registry lookup."""
    if registry is None:
        reg = _default_registry()
    else:
        reg = registry
    if model_string.startswith("sovereign/"):
        return resolve_model_set(model_string, capability=capability,
                                 client_policy=client_policy,
                                 data_class=data_class, registry=reg,
                                 has_tools=has_tools)
    entry = reg.get(model_string)
    if entry:
        return [entry]
    return []


# ======================================================================
# app factory (tests build isolated apps through this)
# ======================================================================
# ----------------------------------------------------------------------
# dead-lane alerts (v0.5.7, owner ruling 2026-11-09)
# ----------------------------------------------------------------------
# Account-class upstream failures (401/402/403) and daily token caps
# mean a rung is DEAD, not rate-limited — the owner wants a warning
# the moment it happens, while the cascade keeps serving from the
# next rungs. One alert per model per day (the store dedups on the
# key), delivered by the existing alert chain.
DEAD_LANE_STATUSES = {401, 402, 403}


def note_lane_dead(app: FastAPI, entry: ModelEntry, cause: str,
                   dedup_cause: Optional[str] = None) -> None:
    # The dedup key carries `dedup_cause` when given: the F-17(a)
    # TPD cause embeds live numbers (counted usage, the triggering
    # estimate), and keying on them would mint a fresh "first alert
    # of the day" for every distinct request — the alert is once per
    # entry per day by design, so its key stays on the stable class.
    app.state.store.add_alert(
        "lane_dead", entry.provider,
        f"lane_dead:{entry.provider}:{entry.id}:{dedup_cause or cause}",
        f"Lane dead: {entry.id} (provider {entry.provider}) — "
        f"{cause}. This is an account/credit/cap failure, not a "
        "rate limit. The cascade is serving from the next rungs "
        "in cost order; fix or top up this provider to restore "
        "the cheap rung.")


def note_sensitive_paid_serve(app: FastAPI, record: RouteRecord,
                              client: ClientPolicy, entry: ModelEntry,
                              cost: float) -> None:
    """v0.9.1 (F-15): sensitive_no_cleared_provider fires on OUTCOMES,
    not on the clearance list's emptiness. Pre-v0.9.1 the alert fired
    pre-serve whenever no owner-cleared candidate sat in the free-first
    set — a permanently-true condition (no provider is cleared), so it
    paged on the first sensitive request of every day while describing
    a paid fallthrough that usually never happened. Now it records
    only the two outcomes that matter: a sensitive request actually
    serving on a paid/premium lane (here), or finding no candidate at
    all (the chat handler's 429 path). The standing posture — who
    served sensitive traffic, and that the cleared set is empty — is
    the governor's daily sensitive_posture_digest."""
    if record.data_class != "sensitive" or entry.lane not in ("paid", "premium"):
        return
    if entry.spillway_sensitive_excluded:
        # Absolute last resort (v0.15.2, owner ruling 2026-12-16:
        # "Serve it — getting the job done wins, alert me"). The
        # wall steered every earlier rung; this serve means zero
        # models were eligible within policy for the turn.
        app.state.store.add_alert(
            "sensitive_excluded_last_resort_serve", client.id,
            f"sensitive_excluded_last_resort:{client.id}:{entry.id}",
            f"Client {client.id}: sensitive request SERVED by "
            f"sensitivity-excluded model {entry.id} (provider "
            f"{entry.provider}, ${cost:.4f}) as absolute last resort "
            "— zero eligible models within policy (free, cleared "
            "paid, cheap and premium rungs all came up empty). "
            "Owner ruling 2026-12-16: getting the job done wins, "
            "with this alert.")
        return
    if entry.sensitive_cleared or \
            entry.provider in client.sensitive_cleared_providers:
        # Owner-cleared provider (deepinfra, cleared fleet-wide
        # 2026-12-16): the serve is inside the sensitive wall, so
        # there is no F-15 outcome to report.
        return
    app.state.store.add_alert(
        "sensitive_no_cleared_provider", client.id,
        f"sensitive_paid_serve:{client.id}",
        f"Client {client.id}: sensitive request SERVED on the "
        f"{entry.lane} lane via {entry.id} (${cost:.4f}) — provider "
        f"{entry.provider} is not owner-cleared for this client, so "
        "the v0.5.5 spillway served it uncleared as a last resort. "
        "(F-15: this alert fires on the outcome, not on the empty "
        "clearance list.)")


def note_stream_abort(app: FastAPI, entry: ModelEntry) -> None:
    """v0.8.2 (F-11): a streaming abort cools the entry in the quota
    store. Selection (build_candidates) and, through it, sticky reuse
    skip a cooling entry with reason ``cooldown_stream_abort`` —
    except when it is the only candidate, where it still serves (a
    cooldown must never manufacture a zero-candidate 429). The
    cooldown is a bounded failure memory for the ONE failure class
    where the client-visible damage is proven (a client's retry
    re-picking a stalling entry); it is not general demotion
    enforcement — J-2's observe-only posture stands for every other
    class, whose would_demote annotations remain advisory."""
    try:
        app.state.store.set_stream_cooldown(
            entry.id, time.time() + app.state.cfg.stream_abort_cooldown_s)
    except Exception:  # noqa: BLE001 — memory must not break serving
        pass


def _file_stamp(path: Path) -> Optional[tuple[int, int, int, int]]:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_dev, found.st_ino, found.st_mtime_ns, found.st_size


def create_app(config: Optional[GatewayConfig] = None,
               upstream_transport: Optional[httpx.BaseTransport] = None,
               sidecar_transport: Optional[httpx.BaseTransport] = None) -> FastAPI:
    cfg = config or GatewayConfig()
    cfg.state_dir.mkdir(parents=True, exist_ok=True)

    registry = load_registry(cfg.resolved_registry_path())
    clients = load_clients(cfg.resolved_clients_path())
    store = QuotaStore(cfg.state_dir / "quota.db")
    governor = Governor(store, emergency=EmergencyConfig(
        enabled=cfg.emergency_enabled, daily_limit_usd=cfg.emergency_daily_usd,
        warn_only=cfg.emergency_warn_only))
    sticky = StickyStore()
    telemetry = Telemetry(cfg.state_dir / "routes.jsonl")
    provider_keys = cfg.load_provider_keys()

    # trust_env=False: provider traffic (carrying API keys) must go direct,
    # never through a proxy picked up from ambient environment variables,
    # and a malformed proxy env var must not be able to kill the gateway.
    upstream_client = httpx.AsyncClient(
        transport=upstream_transport, timeout=httpx.Timeout(120.0, connect=10.0),
        trust_env=False)
    sidecar_client = httpx.AsyncClient(transport=sidecar_transport,
                                       trust_env=False) \
        if sidecar_transport else None
    classifier = Classifier(sidecar_url=cfg.sidecar_url, http_client=sidecar_client)

    app = FastAPI(title="Sovereign Router", version=VERSION)
    app.state.cfg = cfg
    app.state.registry = registry
    # v0.14.0: the model keeper rewrites the registry file; pick the change
    # up without a restart. A file that does not load keeps the old one.
    watched = {"stamp": _file_stamp(cfg.resolved_registry_path()), "next": 0.0}

    def refresh_registry() -> None:
        now = time.monotonic()
        if now < watched["next"]:
            return
        watched["next"] = now + cfg.registry_watch_seconds
        path = cfg.resolved_registry_path()
        stamp = _file_stamp(path)
        if stamp is None or stamp == watched["stamp"]:
            return
        try:
            app.state.registry = load_registry(path)
        except Exception as exc:  # half-written or invalid: try again later
            log.warning("registry change not loaded: %s", type(exc).__name__)
            return
        watched["stamp"] = stamp
        log.info("registry reloaded: %d models", len(app.state.registry.entries))

    app.state.clients = clients
    app.state.store = store
    app.state.governor = governor
    app.state.sticky = sticky
    app.state.telemetry = telemetry
    # v0.10.2 (owner ruling 2026-11-27): production tool-error rates
    # feed tool-bearing selection. The tracker reads the quota store's
    # tool_outcomes ledger (written by the chat handler's judging
    # hook); build_candidates demotes flagged entries within their
    # cost tier. See toolstats.py for gates and basis.
    app.state.toolstats = ToolErrorTracker(store)
    # v0.10.11: burst spreading (in-flight + 429 cooldown hints).
    app.state.spreader = LoadSpreader()
    app.state.tier_tool_stats = tiering.ToolStatsCache(app.state.toolstats)
    app.state.classifier = classifier
    app.state.provider_keys = provider_keys
    app.state.http = upstream_client
    # v0.8.0 (aspect E): observe-only demotion tracker. Selection NEVER
    # reads it in this release; it exists so the attempt ledger and the
    # route records carry what enforcement WOULD do (decision J-2).
    app.state.demotions = DemotionTracker()

    # ------------------------------------------------------------------
    def provider_alert_levels(reg: Registry) -> dict[str, float]:
        levels: dict[str, float] = {}
        for e in reg.entries:
            if e.spend_alert_usd is not None:
                levels[e.provider] = max(levels.get(e.provider, 0.0), e.spend_alert_usd)
        return levels

    def auth_client(request: Request) -> Optional[ClientPolicy]:
        key = extract_bearer_key(request.headers.get("authorization"),
                                 request.headers.get("x-api-key"))
        return app.state.clients.authenticate(key)

    def auth_admin(request: Request) -> bool:
        key = extract_bearer_key(request.headers.get("authorization"),
                                 request.headers.get("x-api-key"))
        return app.state.clients.is_admin(key)

    # ------------------------------------------------------------------
    # candidate selection
    # ------------------------------------------------------------------
    def build_candidates(
        *, client: ClientPolicy, level: int, task_class: str,
        required_quality: int, est_tokens: int, max_tokens: int,
        has_tools: bool, data_class: str,
        premium_permitted: bool, paid_off_reason: str,
        premium_only: bool = False,
        spillway: bool = False,
        sensitive_excluded_last_resort: bool = False,
        relax_tool_context_floor: bool = False,
    ) -> tuple[list[ModelEntry], list[dict[str, str]]]:
        skipped: list[dict[str, str]] = []
        candidates: list[ModelEntry] = []
        cooled: list[ModelEntry] = []
        now = time.time()
        for entry in app.state.registry.entries:
            def skip(reason: str) -> None:
                skipped.append({"model": entry.id, "reason": reason})

            if not client.model_allowed(entry.id):
                skip("client_model_excluded"); continue
            if not entry.enabled:
                skip("disabled"); continue
            if data_class == "sensitive" and entry.spillway_sensitive_excluded \
                    and not (sensitive_excluded_last_resort
                             and entry.lane in ("paid", "premium")):
                # Per-model sensitive exclusion (v0.5.6): the owner's
                # spillway ruling relaxes the clearance wall for the
                # paid pool in general, but a flagged provider's data
                # posture was never cleared for sensitive traffic
                # (SiliconFlow — probe 2026-11-07), so a flagged entry
                # is not a candidate for a sensitive request in ANY
                # pass, this one included. The check sits outside the
                # `not spillway` wall below on purpose: the spillway
                # must not relax it. The ONE exception is the
                # absolute-last-resort rung (v0.15.2, owner ruling
                # 2026-12-16 "serve it — alert me"), which passes
                # sensitive_excluded_last_resort=True only after every
                # in-policy rung came up empty, and alerts on serve.
                # Non-sensitive requests never see
                # this branch; the entry keeps its cost-order place.
                skip("sensitive_spillway_excluded"); continue
            if entry.public_data_only and data_class != "public":
                skip("public_data_only"); continue
            if premium_only and entry.lane != "premium":
                # Explicit premium request (alias): only the premium lane
                # may serve it — falling back to a paid model would
                # silently change what the client asked for.
                skip("explicit_premium_only"); continue
            if spillway:
                # Spillway pass (v0.5.5): paid + premium entries only.
                # Free entries were the first pass's business — their
                # skip reasons are already on the route row; re-listing
                # them here would only duplicate it. The lane list and
                # the per-client premium gate do not apply in this pass
                # (uniform last resort, owner ruling 2026-11-07).
                if entry.lane not in ("paid", "premium"):
                    continue
            elif entry.lane == "premium":
                if not premium_permitted:
                    skip("premium_not_allowed"); continue
            elif not client.lane_allowed(entry.lane):
                skip("lane_not_allowed"); continue
            if paid_off_reason and entry.lane in ("paid", "premium"):
                skip(paid_off_reason); continue
            if not app.state.provider_keys.get(entry.provider):
                # No usable key loaded for this provider (missing or
                # empty keys/<provider>.key): the provider is
                # unavailable, full stop. Skipping at selection time
                # keeps a keyless provider from burning a failover
                # attempt on an unauthenticated upstream call, and a
                # request can never fail *because* a provider is
                # keyless — the next candidate simply serves.
                skip("provider_key_missing"); continue
            if data_class == "sensitive" and not spillway:
                cleared = entry.sensitive_cleared or \
                    entry.provider in client.sensitive_cleared_providers
                if entry.lane == "public-only-free":
                    skip("sensitive_public_lane"); continue
                if not cleared and entry.lane != "private-free":
                    # Uncleared paid/premium may not receive secrets; the
                    # private-free lane is the spec's fallback (strongest
                    # verified no-retention terms) and stays eligible.
                    # (In the spillway pass this wall is relaxed by the
                    # owner's 2026-11-07 ruling — see
                    # build_spillway_candidates.)
                    skip("sensitive_not_cleared"); continue
            if has_tools and not entry.supports_tools:
                skip("tools_unsupported"); continue
            if _selection_quality(entry, task_class, has_tools) \
                    < required_quality:
                skip("quality_below_required"); continue
            if has_tools and not relax_tool_context_floor \
                    and est_tokens >= TOOL_CONTEXT_FLOOR_TOKENS \
                    and _tool_context_quality(entry, task_class) \
                    < max(TOOL_CONTEXT_QUALITY_FLOOR, required_quality):
                skip(TOOL_CONTEXT_FLOOR_REASON); continue
            # Fit = the *input* fits; max_tokens is clamped to the
            # model's remaining room at call time, so only a minimal
            # output reserve (64 tokens) is required here.
            if est_tokens + MIN_OUTPUT_TOKENS > entry.context_tokens:
                skip("context_too_small"); continue
            if not entry.is_verified(now):
                skip("unverified_expired"); continue
            reason = app.state.store.check_provider_limits(
                entry.provider, entry.limits, est_tokens, now)
            if reason:
                if reason == "rate_limited_tpd":
                    # F-17(a) (v0.9.1): the cause must state what was
                    # actually consumed vs the cap AND the estimate
                    # that tripped it. The pre-v0.9.1 string asserted
                    # "exhausted" even when usage was zero and a single
                    # oversized request estimate alone exceeded the cap
                    # (Aion, 2026-11-15: 0 / 20,000 used, estimate
                    # 67,274).
                    cap = int(entry.limits.get("tpd") or 0)
                    day_start = time.mktime(time.strptime(
                        time.strftime("%Y-%m-%d", time.localtime(now)),
                        "%Y-%m-%d"))
                    _, counted = app.state.store.window_usage(
                        entry.provider, day_start, now + 1)
                    note_lane_dead(
                        app, entry,
                        f"daily token cap (TPD): {counted:,} / {cap:,} "
                        f"tokens used today; this request's estimate "
                        f"{est_tokens:,} tokens exceeds the cap",
                        dedup_cause="daily token cap (TPD)")
                skip(reason); continue
            # v0.8.2 (F-11): stream-abort cooldown. Checked last, so a
            # cooled entry in the list is one that passed EVERY other
            # gate — which is what makes the only-candidate restore
            # below sound: restoring it recreates no other violation.
            cooldown_until = app.state.store.stream_cooldown_until(entry.id)
            if cooldown_until is not None and cooldown_until > now:
                cooled.append(entry)
                skip("cooldown_stream_abort"); continue
            candidates.append(entry)

        # v0.10.2 (owner ruling 2026-11-27): production tool-error
        # demotion, tool-bearing requests only. A flagged entry (see
        # toolstats.py: >=25% production tool-error rate on >=50
        # judged turns, rolling 72h) is reordered behind every
        # non-flagged entry IN ITS COST TIER — the sort key gains a
        # tier bucket and a flag bit ahead of cost — so free-first is
        # absolute (a flagged free entry still precedes every paid
        # candidate; demotion can never push a turn to paid while a
        # non-flagged free entry exists) and the entry is never
        # removed: it remains in the list, reachable by failover and
        # by pin, and still serves when it is all that is left.
        # Non-tool requests take the exact pre-v0.10.2 key.
        tool_flagged = app.state.toolstats.flagged() if has_tools \
            else set()

        def sort_key(e: ModelEntry) -> tuple:
            est_out = max_tokens // 2
            cost = e.estimate_cost(est_tokens, est_out)
            quality = -_selection_quality(e, task_class, has_tools)
            latency = e.latency_p50_ms or 99_999
            if has_tools:
                # v0.11.0 quality-first sort, tool turns only (owner
                # directive 2026-11-28): lane-bucketed — inside the
                # FREE bucket quality leads (best free for the task
                # first), inside the PAID bucket cost leads with
                # quality breaking ties (best cheap), premium last.
                # The flag bit stays ahead of both orderings. Non-tool
                # requests keep the exact legacy keys below.
                tier = tier_of(e.lane)
                flag = 1 if e.id in tool_flagged else 0
                if tier == 0:
                    return (0, flag, quality, cost, latency)
                if tier == 1:
                    return (1, flag, cost, quality, latency)
                return (2, flag, cost, quality, latency)
            if tool_flagged:
                return (0 if e.lane in FREE_LANES else 1,
                        1 if e.id in tool_flagged else 0,
                        cost, quality, latency)
            return (cost, quality, latency)

        candidates.sort(key=sort_key)
        if not candidates and cooled:
            # Only-candidate exception: every otherwise-eligible entry
            # is cooling. Serve from the cooled set rather than
            # manufacturing a zero-candidate 429 — a possibly-stalling
            # model beats a certainly-failed turn, and its next abort
            # simply refreshes the cooldown. The route row shows both
            # the cooldown skip and this bypass annotation.
            candidates = sorted(cooled, key=sort_key)
            for e in candidates:
                skipped.append({"model": e.id,
                                "reason": "cooldown_bypassed_only_candidate"})
        if tool_flagged:
            # Flagged PAID entries keep the v0.10.2 within-tier
            # demotion annotation. Flagged FREE entries are annotated
            # by the quality-first partition below instead
            # (tool_error_rate_excluded — they leave the free pass).
            for e in candidates:
                if e.id in tool_flagged and e.lane not in FREE_LANES:
                    skipped.append({"model": e.id,
                                    "reason": "tool_error_rate_demoted"})
        # v0.10.11 (owner go 2026-11-28 1:40 AM MT): burst spreading.
        # Reorders WITHIN a tier only (free / paid / premium, plus the
        # tool-flag bit): entries that 429'd in the last few seconds go
        # to the back of their tier, and contended equal-rank bands are
        # spread by in-flight count with a seedable RNG tie-break. With
        # no load the order is unchanged. See spread.py.
        spreader = app.state.spreader
        if spreader.enabled and len(candidates) > 1:
            def _tier_key(e: ModelEntry) -> tuple:
                return (tier_of(e.lane),
                        1 if e.id in tool_flagged else 0)
            candidates, moved = spreader.reorder(
                candidates, tier_key=_tier_key,
                quality=lambda e: _selection_quality(e, task_class, has_tools),
                cost=lambda e: e.estimate_cost(est_tokens, max_tokens // 2))
            for mid in moved:
                skipped.append({"model": mid,
                                "reason": "burst_cooldown_deprioritized"})
        if has_tools:
            # v0.11.0 quality-first partition: held-out free entries
            # (sub-floor or telemetry-flagged — see _held_out_reason)
            # move to a tail BEHIND the paid lane. Not removal: the
            # tail stays in the list, reachable when every qualified
            # candidate is exhausted, and pins still force-insert over
            # it (apply_pin runs after selection). Runs after the
            # burst spreader so the spreader's within-tier reorder can
            # never pull a held entry back into the free pass.
            main: list[ModelEntry] = []
            tail: list[ModelEntry] = []
            for e in candidates:
                reason = _held_out_reason(e, task_class, has_tools,
                                          tool_flagged)
                if reason is None:
                    main.append(e)
                else:
                    tail.append(e)
                    skipped.append({"model": e.id, "reason": reason})
            candidates = main + tail
        candidates = _rest_to_back(app, candidates, skipped)
        return candidates, skipped

    def build_spillway_candidates(
        *, client: ClientPolicy, level: int, task_class: str,
        required_quality: int, est_tokens: int, max_tokens: int,
        has_tools: bool, data_class: str, paid_off_reason: str,
        exclude_ids: frozenset = frozenset(),
        premium_permitted: bool = False,
    ) -> tuple[list[ModelEntry], list[dict[str, str]]]:
        """Free-first / paid-spillway pass (v0.5.5, owner ruling
        2026-11-07: "allow paid models when we burn up the free — but
        the priority should be free processing FIRST", sensitive turns
        included, cheapest paid first).

        Runs ONLY when normal free-first selection produced ZERO
        eligible candidates, or every one of them failed upstream: the
        turn would otherwise be a hard 429. Selection re-runs over the
        paid + premium entries in the gateway's normal cost order
        (cheapest paid first; premium/gpt-5.5 sorts last by price —
        which is where the v0.5.4 rescue pin's effect now lives; the
        pin flag and the v0.5.3 rescue path are gone, this is the one
        mechanism).

        Origin: the 2026-11-06 Hermes dead end (36x 429 in a day). An
        hourly email-triage turn classified sensitive + L4 + infra at
        ~45k tokens had exactly one free candidate, TPM-walled at
        8k/min by size alone; paid was barred by the sensitive wall and
        premium by the client gate, and the v0.5.3 rescue deliberately
        excluded hermes — a policy dead end, not a defect.

        Relaxed in this pass ONLY:
          * the sensitive provider-clearance wall — the owner cleared
            paid providers to receive sensitive turns as the spillway
            of last resort;
          * the per-client premium gate and lane list — the pass is a
            uniform last resort for all three clients. Explicit
            premium requests and explicit model pins never reach it
            (callers gate on alias-based auto-selection), so it is not
            a premium unlock.
        Still binding: enabled/verified entries, tools support, the
        quality floor (with the same level-5 -> quality-4 fallback as
        normal selection), context fit, provider rate limits
        (TPM/RPM/RPD/TPD), per-model sensitive exclusions
        (``spillway_sensitive_excluded``, v0.5.6 — a flagged provider
        is out for sensitive turns even here), provider key presence,
        and the governor's emergency paid-lane
        switch, which vetoes the pass outright (its reason lands in
        the skip list via build_candidates). Governor steering
        (above-target quality delta is already inside required_quality;
        the cheapest-quality-4 narrowing and premium-explicit-only
        rules) shapes normal selection only — a last-resort pass that
        recreated the dead end above target would defeat its purpose.

        ``exclude_ids`` drops entries already attempted upstream this
        turn (execution-time engagement after failover exhaustion).
        """
        candidates, skipped = build_candidates(
            client=client, level=level, task_class=task_class,
            required_quality=required_quality, est_tokens=est_tokens,
            max_tokens=max_tokens, has_tools=has_tools,
            data_class=data_class, premium_permitted=True,
            paid_off_reason=paid_off_reason, spillway=True)
        if not candidates and level == 5 and required_quality >= 5:
            # Mirror normal selection's level-5 fallback: quality 4
            # may serve a level-5 turn rather than failing it.
            candidates2, skipped2 = build_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=4, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=has_tools,
                data_class=data_class, premium_permitted=True,
                paid_off_reason=paid_off_reason, spillway=True)
            if candidates2:
                candidates = candidates2
                skipped = skipped + skipped2 + [
                    {"model": "-", "reason": "level5_fallback_quality4"}]
        floor = required_quality
        if any(sk.get("reason") == "level5_fallback_quality4" for sk in skipped):
            floor = 4
        if exclude_ids:
            candidates = [c for c in candidates if c.id not in exclude_ids]
        # v0.15.2 never-dead-end cascade (owner ruling 2026-12-16),
        # superseding v0.10.5's premium-on-congestion strip: premium
        # is the last in-policy rung for every client, hermes
        # included. It is never stripped from this pass; when the
        # request does not itself permit premium it is positioned
        # after PAID_ATTEMPTS_BEFORE_PREMIUM paid attempts so cheap
        # still goes first and premium stays reachable inside the
        # depth cap. It serves only when free and cheap cannot.
        if not premium_permitted and any(
                c.lane == "premium" for c in candidates):
            paid = [c for c in candidates if c.lane == "paid"]
            premium = [c for c in candidates if c.lane == "premium"]
            head = paid[:PAID_ATTEMPTS_BEFORE_PREMIUM]
            tail = paid[PAID_ATTEMPTS_BEFORE_PREMIUM:]
            candidates = head + premium + tail
            for c in premium:
                skipped.append({"model": c.id,
                                "reason": PREMIUM_LAST_RESORT_REASON})
        # Quality-floor final rung: still zero candidates means every
        # in-policy paid/premium entry is below the quality floor
        # (context/tools/wall already applied). Serving the best
        # available quality beats a dead turn (owner ruling
        # 2026-12-16: appropriate model, get the job done); ordering
        # is best-quality-first because fit outranks price here.
        if not candidates and floor > 1:
            relaxed, relaxed_skipped = build_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=1, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=has_tools,
                data_class=data_class, premium_permitted=True,
                paid_off_reason=paid_off_reason, spillway=True,
                relax_tool_context_floor=True)
            relaxed = [c for c in relaxed if c.id not in exclude_ids]
            if relaxed:
                relaxed.sort(key=lambda e: (
                    -_selection_quality(e, task_class, has_tools),
                    e.estimate_cost(est_tokens, max_tokens // 2),
                    e.latency_p50_ms or 99_999))
                candidates = relaxed
                skipped = skipped + relaxed_skipped + [
                    {"model": "-", "reason": QUALITY_RELAXED_REASON}]
        # Sensitivity-excluded absolute last resort (sensitive turns
        # only; owner ruling 2026-12-16: "Serve it — getting the job
        # done wins, alert me"). Excluded entries ride at the very
        # tail, behind free/cleared/cheap/premium and the quality
        # rung, so the wall steers every earlier rung and yields
        # only when the alternative is a dead turn. Serving one
        # fires sensitive_excluded_last_resort_serve at serve time
        # (note_sensitive_paid_serve) naming provider/model.
        if data_class == "sensitive":
            for rung_floor in (floor, 1) if floor > 1 else (1,):
                ex_candidates, _ = build_candidates(
                    client=client, level=level, task_class=task_class,
                    required_quality=rung_floor, est_tokens=est_tokens,
                    max_tokens=max_tokens, has_tools=has_tools,
                    data_class=data_class, premium_permitted=True,
                    paid_off_reason=paid_off_reason, spillway=True,
                    sensitive_excluded_last_resort=True,
                    relax_tool_context_floor=(rung_floor == 1))
                excluded = [c for c in ex_candidates
                            if c.spillway_sensitive_excluded
                            and c.id not in exclude_ids
                            and c not in candidates]
                if excluded:
                    excluded.sort(key=lambda e: (
                        -_selection_quality(e, task_class, has_tools),
                        e.estimate_cost(est_tokens, max_tokens // 2),
                        e.latency_p50_ms or 99_999))
                    candidates = candidates + excluded
                    skipped.append(
                        {"model": "-",
                         "reason": SENSITIVE_EXCLUDED_LAST_RESORT_REASON})
                    for c in excluded:
                        skipped.append(
                            {"model": c.id,
                             "reason": SENSITIVE_EXCLUDED_LAST_RESORT_REASON})
                    break
        return candidates, skipped

    def build_stepup_candidates(
        *, client: ClientPolicy, level: int, task_class: str,
        required_quality: int, est_tokens: int, max_tokens: int,
        has_tools: bool, data_class: str, paid_off_reason: str,
        exclude_ids: frozenset = frozenset(),
    ) -> tuple[list[ModelEntry], list[dict[str, str]]]:
        """Quality-first step-up pass (v0.11.0): paid entries only,
        through the NORMAL selection gates.

        Engaged by the execution walk after FREE_ATTEMPT_LIMIT failed
        free attempts — the turn steps up to the best cheap model
        instead of walking the rest of the free bench. Unlike the
        spillway this pass relaxes NOTHING: it re-runs build_candidates
        with the premium lane off and keeps only paid entries, so the
        sensitive wall applies in full (cleared paid only — for a
        sensitive turn with no cleared paid entry it returns empty and
        the free walk + exhaustion spillway proceed exactly as
        before), the client's lane list applies, and the governor's
        emergency paid veto applies. The step-up exists to bound
        latency burn, never to move a security boundary."""
        candidates, skipped = build_candidates(
            client=client, level=level, task_class=task_class,
            required_quality=required_quality, est_tokens=est_tokens,
            max_tokens=max_tokens, has_tools=has_tools,
            data_class=data_class, premium_permitted=False,
            paid_off_reason=paid_off_reason)
        if not candidates and level == 5 and required_quality >= 5:
            candidates2, skipped2 = build_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=4, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=has_tools,
                data_class=data_class, premium_permitted=False,
                paid_off_reason=paid_off_reason)
            if candidates2:
                candidates = candidates2
                skipped = skipped + skipped2 + [
                    {"model": "-", "reason": "level5_fallback_quality4"}]
        paid = [c for c in candidates if c.lane == "paid"
                and c.id not in exclude_ids]
        # Only paid-lane decisions belong on the route row from this
        # pass; the free entries' reasons were the first pass's
        # business (same convention as the spillway pass).
        paid_skips = [s for s in skipped
                      if (app.state.registry.get(s["model"]) is not None
                          and app.state.registry.get(s["model"]).lane == "paid")
                      or s["model"] == "-"]
        return paid, paid_skips

    # ------------------------------------------------------------------
    # explicit model pins (Cycle 1 aspect G; ruling J-1, 2026-11-12)
    # ------------------------------------------------------------------
    def pin_safety_reason(entry: ModelEntry, client: ClientPolicy,
                          data_class: str) -> Optional[str]:
        """The two hard boundaries a pin may NOT override (J-1): the
        entry must be enabled, and a sensitive request's pin must satisfy
        the same sensitive wall normal selection applies — the per-model
        exclusion, the public-lane bar, and provider clearance.
        Everything else about selection (quality floor, cost order,
        context fit, provider limits) stays pin-overridable: that is
        what makes pins useful for testing and for the voice stack.
        Returns the build_candidates-style skip reason, or None."""
        if not client.model_allowed(entry.id):
            return "client_model_excluded"
        if not entry.enabled:
            return "disabled"
        if entry.public_data_only and data_class != "public":
            return "public_data_only"
        if data_class == "sensitive":
            if entry.spillway_sensitive_excluded:
                return "sensitive_spillway_excluded"
            if entry.lane == "public-only-free":
                return "sensitive_public_lane"
            cleared = entry.sensitive_cleared or \
                entry.provider in client.sensitive_cleared_providers
            if not cleared and entry.lane != "private-free":
                return "sensitive_not_cleared"
        return None

    def apply_pin(candidates: list[ModelEntry],
                  explicit_entry: Optional[ModelEntry],
                  client: ClientPolicy, data_class: str,
                  paid_off_reason: str
                  ) -> tuple[list[ModelEntry], Optional[dict[str, str]]]:
        """Move a client's explicit model pin to the front of the
        candidate list, force-inserting it when selection left it out
        for an overridable reason only. Live and shadow selection share
        this one implementation so /v1/shadow predicts the live pin
        outcome exactly (the pre-v0.7.0 shadow only reordered a pin
        already in candidates and diverged on every force-insert case).

        Returns (candidates, blocked) where blocked is a skip annotation
        when a J-1 hard boundary stopped the pin, else None. Blocks for
        non-safety reasons (lane membership, governor paid-off, missing
        provider key) stay silent here — build_candidates already put
        those reasons on the route row."""
        if explicit_entry is None:
            return candidates, None
        if explicit_entry in candidates:
            candidates.remove(explicit_entry)
            candidates.insert(0, explicit_entry)
            return candidates, None
        reason = pin_safety_reason(explicit_entry, client, data_class)
        if reason is not None:
            return candidates, {"model": explicit_entry.id,
                                "reason": f"pin_blocked:{reason}"}
        if explicit_entry.lane in client.lanes and not (
                paid_off_reason and explicit_entry.lane in ("paid", "premium")) \
                and app.state.provider_keys.get(explicit_entry.provider):
            candidates.insert(0, explicit_entry)
        return candidates, None

    # ------------------------------------------------------------------
    # upstream call helpers
    # ------------------------------------------------------------------
    def upstream_body(body: dict[str, Any], entry: ModelEntry,
                      est_tokens: int, stream: bool,
                      max_tokens_override: Optional[int] = None) -> dict[str, Any]:
        out: dict[str, Any] = {k: v for k, v in body.items() if k in ALLOWED_FIELDS}
        out["model"] = entry.model
        out["stream"] = stream
        room = entry.context_tokens - est_tokens
        requested = int(max_tokens_override or body.get("max_tokens")
                        or body.get("max_completion_tokens")
                        or _default_max_tokens(body))
        budget = max(64, min(requested, room)) if room > 64 else requested
        if entry.completion_tokens_param:
            # OpenAI's gpt-5.5 rejects max_tokens outright ("Unsupported
            # parameter: 'max_tokens'... Use 'max_completion_tokens'
            # instead") — live-diagnosed 2026-11-03, when every premium
            # call upstream-400'd and surfaced as a 429. Entries flagged
            # completion_tokens_param get the budget under the name the
            # upstream accepts.
            out.pop("max_tokens", None)
            out["max_completion_tokens"] = budget
        else:
            out["max_tokens"] = budget
        # extra_body: provider-specific fields (e.g. OpenRouter
        # data_collection=deny) merged one level deep.
        for k, v in entry.extra_body.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                merged = dict(out[k]); merged.update(v); out[k] = merged
            else:
                out[k] = v
        if _reasoning_effort_stripped(entry):
            # Poison-field guard (v0.6.1): this upstream 400s on a
            # top-level reasoning_effort; strip it no matter whether
            # the client or the entry's extra_body put it there.
            out.pop("reasoning_effort", None)
        # Value shaping (v0.10.3): two last-resort upstreams 400 on
        # specific reasoning_effort VALUES rather than the field
        # itself; rewrite to the value their own error text names.
        _shape_reasoning_effort(entry, out)
        if _temperature_stripped(entry):
            # Temperature guard (v0.10.3): this upstream 400s on any
            # non-default temperature; omit the field so the upstream
            # default applies, no matter what the client sent.
            out.pop("temperature", None)
        if _needs_thought_signature_bypass(entry):
            # Gemini 3 signature validation (v0.10.1): tool calls the
            # conversation inherited from other models carry no Google
            # thought_signature and hard-400 on replay; attach the
            # documented bypass value where a signature is absent.
            out["messages"] = _with_thought_signature_bypass(
                out.get("messages"))
        if _needs_reasoning_content_pad(entry) and _tool_shaped(out):
            # DeepSeek thinking-mode pass-back (v0.10.2): assistant
            # history without reasoning_content hard-400s on
            # tool-shaped requests; pad the empty string where a real
            # value is absent (DeepSeek's documented requirement,
            # Hermes' shipped fix shape).
            out["messages"] = _with_reasoning_content_pad(
                out.get("messages"))
        if stream:
            opts = dict(out.get("stream_options") or {})
            opts["include_usage"] = True
            out["stream_options"] = opts
        return out

    def upstream_headers(entry: ModelEntry) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = app.state.provider_keys.get(entry.provider)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def call_upstream(entry: ModelEntry, payload: dict[str, Any]) -> httpx.Response:
        url = f"{entry.effective_base_url}/chat/completions"
        return await app.state.http.post(url, json=payload,
                                         headers=upstream_headers(entry))

    # ------------------------------------------------------------------
    # routes: meta
    # ------------------------------------------------------------------
    @app.get("/health")
    async def health() -> dict[str, Any]:
        now = time.time()
        last_poll = app.state.store.last_poll_ts()
        since_poll = None if last_poll is None else now - last_poll
        alert_chain_ok = since_poll is not None and since_poll <= 1800
        paid_off, _ = app.state.governor.paid_lanes_off(now)
        return {
            "status": "ok",
            "version": VERSION,
            # Spec: /health flags the alert chain degraded when no poll
            # has arrived for 30 minutes (n8n polls /admin/costs).
            "alert_chain": {
                "status": "ok" if alert_chain_ok else "degraded",
                "last_poll_ts": last_poll,
                "seconds_since_poll": since_poll,
            },
            "classifier_sidecar": await app.state.classifier.health(),
            "registry_models": len(app.state.registry.entries),
            "clients": sorted(app.state.clients.clients),
            "emergency_paid_lane_switch": {
                "enabled": app.state.governor.emergency.enabled,
                "daily_limit_usd": app.state.governor.emergency.daily_limit_usd,
                "warn_only": app.state.governor.emergency.warn_only,
                "tripped": paid_off,
            },
            "sensitivity_log_only": cfg.sensitivity_log_only,
            "breaker": {
                "enforced": cfg.breaker_enforce,
                "resting_entries": sum(
                    1 for e in app.state.registry.entries
                    if e.enabled and _resting(app, e)),
            },
        }

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        refresh_registry()
        data = [{"id": alias, "object": "model", "owned_by": "sovereign-router"}
                for alias in ALIASES]
        data += [{"id": e.id, "object": "model", "owned_by": e.provider}
                 for e in app.state.registry.entries if e.enabled]
        return {"object": "list", "data": data}

    @app.get("/v1/quota")
    async def quota(request: Request) -> Any:
        client = auth_client(request)
        if client is None:
            return _err(401, "invalid API key", "authentication_error")
        now = time.time()
        day0 = time.mktime(time.strptime(
            time.strftime("%Y-%m-%d", time.localtime(now)), "%Y-%m-%d"))
        providers: dict[str, Any] = {}
        for entry in app.state.registry.entries:
            n, t = app.state.store.window_usage(entry.provider, day0, now + 1)
            providers[entry.provider] = {
                "requests_today": n, "tokens_today": t,
                "limits": entry.limits,
                "spend_alert_usd": entry.spend_alert_usd,
            }
        return {
            "client": client.id,
            "spent_today_usd": app.state.governor.client_spent_today(client.id, now),
            "daily_target_usd": client.daily_target_usd,
            "providers": providers,
        }

    @app.get("/v1/usage")
    async def usage(request: Request) -> Any:
        """Usage scoped to the caller's key — a client only ever sees
        its own usage."""
        client = auth_client(request)
        if client is None:
            return _err(401, "invalid API key", "authentication_error")
        now = time.time()
        day0 = time.mktime(time.strptime(
            time.strftime("%Y-%m-%d", time.localtime(now)), "%Y-%m-%d"))
        month0 = time.mktime(time.strptime(
            time.strftime("%Y-%m-01", time.localtime(now)), "%Y-%m-%d"))
        return {
            "today": app.state.store.client_usage(client.id, day0, now + 1),
            "month": app.state.store.client_usage(client.id, month0, now + 1),
        }

    # ------------------------------------------------------------------
    # routes: admin
    # ------------------------------------------------------------------
    @app.post("/admin/reload")
    async def admin_reload(request: Request) -> Any:
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        app.state.registry = load_registry(cfg.resolved_registry_path())
        app.state.clients = load_clients(cfg.resolved_clients_path())
        app.state.provider_keys = cfg.load_provider_keys()
        return {"reloaded": True, "models": len(app.state.registry.entries),
                "clients": sorted(app.state.clients.clients)}

    @app.get("/admin/clients")
    async def admin_clients(request: Request) -> Any:
        """Per-client lifecycle and activity for the console. No key material."""
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        now = time.time()
        last = app.state.store.client_last_used()
        return {"clients": {
            cid: {"disabled": c.disabled,
                  "last_used_at": last.get(cid),
                  "spent_today_usd": app.state.governor.client_spent_today(cid, now),
                  "daily_target_usd": c.daily_target_usd}
            for cid, c in app.state.clients.clients.items()}}

    @app.get("/admin/routes")
    async def admin_routes(request: Request) -> Any:
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        return app.state.telemetry.stats(time.time() - 86_400)

    @app.get("/admin/health")
    async def admin_health(request: Request) -> Any:
        """Per-route health for the console: resting state from the failure
        memory plus the last 24 h of outcomes. Read only; no key material,
        no prompt text."""
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        now = time.time()
        seen: dict[str, dict[str, Any]] = {}
        for r in app.state.telemetry.recent(now - 86_400):
            if not r.model:
                continue
            row = seen.setdefault(r.model, {"requests": 0, "failures": 0, "last_ts": 0.0,
                                            "latency_ms": 0.0})
            row["requests"] += 1
            row["failures"] += 1 if (r.status >= 400 or r.upstream_failure) else 0
            row["latency_ms"] += r.latency_upstream_ms
            row["last_ts"] = max(row["last_ts"], r.ts)
        routes = []
        for e in app.state.registry.entries:
            if not e.enabled:
                continue
            row = seen.get(e.id, {})
            n = row.get("requests", 0)
            routes.append({
                "id": e.id, "provider": e.provider, "lane": e.lane,
                "resting": _resting(app, e),
                "requests_24h": n, "failures_24h": row.get("failures", 0),
                "avg_upstream_ms": round(row["latency_ms"] / n) if n else None,
                "last_request_ts": row.get("last_ts") or None,
            })
        return {"enforced": app.state.cfg.breaker_enforce, "routes": routes,
                "generated_at": now}

    @app.get("/admin/traces")
    async def admin_traces(request: Request, limit: int = 50, client: str = "",
                           model: str = "", failed: int = 0) -> Any:
        """Recent routing decisions (newest first) for the console's request
        view. Telemetry only ever holds scalar fields, never prompt or reply text."""
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        limit = min(max(limit, 1), 200)
        out = []
        for r in reversed(app.state.telemetry.recent(time.time() - 86_400)):
            if client and r.client != client:
                continue
            if model and r.model != model:
                continue
            if failed and not (r.status >= 400 or r.upstream_failure):
                continue
            out.append({
                "ts": r.ts, "client": r.client, "model": r.model, "lane": r.lane,
                "level": r.level, "task_class": r.task_class, "status": r.status,
                "escalated": r.escalated, "escalation_reasons": r.escalation_reasons[:5],
                "upstream_failure": r.upstream_failure, "stream": r.stream,
                "data_class": r.data_class, "override": r.override,
                "latency_ms": {"classify": r.latency_classify_ms, "queue": r.latency_queue_ms,
                               "upstream": r.latency_upstream_ms},
                "tokens": {"input": r.input_tokens, "output": r.output_tokens,
                           "cached": r.cached_tokens},
                "cost_usd": r.cost_usd, "skipped": r.skipped[:12], "signals": r.signals[:10],
            })
            if len(out) >= limit:
                break
        return {"traces": out}

    @app.get("/admin/alerts/recent")
    async def admin_alerts_recent(request: Request, days: int = 7) -> Any:
        """Alert history for the console. Unlike /admin/alerts and /admin/costs
        this does not count as the alert-chain heartbeat and evaluates nothing."""
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        days = min(max(days, 1), 60)
        return {"alerts": list(reversed(app.state.store.alerts_since(time.time() - days * 86_400)))}

    @app.get("/admin/costs")
    async def admin_costs(request: Request) -> Any:
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        now = time.time()
        # This endpoint IS the alert-chain poll (spec: n8n polls it every
        # 15 min): record the heartbeat and surface pending alerts.
        app.state.store.record_poll(now)
        app.state.governor.evaluate_alerts(
            app.state.clients.clients, provider_alert_levels(app.state.registry), now,
            sensitive_cleared_entries=sum(
                1 for e in app.state.registry.entries if e.sensitive_cleared))
        day0 = time.mktime(time.strptime(
            time.strftime("%Y-%m-%d", time.localtime(now)), "%Y-%m-%d"))
        month0 = time.mktime(time.strptime(
            time.strftime("%Y-%m-01", time.localtime(now)), "%Y-%m-%d"))
        return {
            "today": app.state.store.costs_breakdown(day0, now + 1),
            "month": app.state.store.costs_breakdown(month0, now + 1),
            "alerts": app.state.store.alerts_since(day0),
            "emergency_paid_lane_switch": {
                "enabled": app.state.governor.emergency.enabled,
                "warn_only": app.state.governor.emergency.warn_only,
                "tripped": app.state.governor.paid_lanes_off(now)[0],
            },
        }

    @app.post("/admin/killswitch")
    async def admin_killswitch(request: Request) -> Any:
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        try:
            payload = await request.json()
        except Exception:
            return _err(400, "JSON body required", "invalid_request")
        if payload.get("clear_emergency"):
            app.state.governor.clear_emergency()
            return {"emergency_cleared": True}
        client_id = payload.get("client_id")
        active = bool(payload.get("active", True))
        if not client_id or app.state.clients.get(client_id) is None:
            return _err(400, "unknown client_id", "invalid_request")
        app.state.store.set_killswitch(client_id, active)
        return {"client_id": client_id, "killswitch_active": active}

    @app.get("/admin/alerts")
    async def admin_alerts(request: Request, after: int = 0) -> Any:
        """Pulled-alerts outbox (ported from the parallel GitHub build in
        the 2026-11-02 convergence): n8n polls with the last id it saw
        and checkpoints by id. Polling here also counts as the alert
        chain heartbeat, same as /admin/costs."""
        if not auth_admin(request):
            return _err(401, "admin key required", "authentication_error")
        now = time.time()
        app.state.store.record_poll(now)
        app.state.governor.evaluate_alerts(
            app.state.clients.clients, provider_alert_levels(app.state.registry), now,
            sensitive_cleared_entries=sum(
                1 for e in app.state.registry.entries if e.sensitive_cleared))
        alerts = app.state.store.alerts_after(after)
        return {"alerts": alerts,
                "last_id": alerts[-1]["id"] if alerts else after}

    # ------------------------------------------------------------------
    # shadow mode: the routing decision with no upstream call
    # (ported from the parallel GitHub build, 2026-11-02 convergence;
    # also the Phase 3 OpenClaw shadow-mode mechanism)
    # ------------------------------------------------------------------
    @app.post("/v1/shadow")
    async def shadow(request: Request) -> Any:
        refresh_registry()
        client = auth_client(request)
        # The console's "Test this client" button: the admin key may ask for a
        # decision as a named client, so no client key is ever pasted. Shadow
        # calls no model and writes no usage.
        as_client = request.headers.get("x-sovereign-as-client")
        if client is None and as_client and auth_admin(request):
            client = app.state.clients.get(as_client)
            if client is None:
                return _err(404, "unknown client", "invalid_request")
        if client is None:
            return _err(401, "invalid API key", "authentication_error")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "request body must be JSON", "invalid_request")
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list) \
                or not body["messages"]:
            return _err(400, "messages must be a non-empty list", "invalid_request")
        bad_shape = _normalize_chat_body(body)
        if bad_shape is not None:
            return bad_shape
        if app.state.governor.killswitch_active(client.id):
            return _err(403, f"client {client.id} is stopped by the admin killswitch",
                        "killswitch_active")

        messages: list[dict[str, Any]] = body["messages"]
        requested_model = str(body.get("model") or "auto")
        max_tokens = int(body.get("max_tokens") or DEFAULT_MAX_TOKENS)
        alias = requested_model if requested_model in ALIASES else None
        explicit_entry = app.state.registry.get(requested_model) \
            if alias is None else None
        if explicit_entry is not None and not client.model_allowed(explicit_entry.id):
            return _err(403, "model is excluded for this client", "client_model_excluded")
        if explicit_entry is not None and not client.lane_allowed(explicit_entry.lane):
            return _err(403, f"lane {explicit_entry.lane} is not allowed for "
                             f"client {client.id}", "lane_not_allowed")
        if alias == "premium" and not client.premium_allowed:
            return _err(403, "premium lane is not allowed for this client",
                        "lane_not_allowed")
        level_override: Optional[int] = None
        raw_override = request.headers.get("x-sovereign-level")
        if raw_override:
            try:
                level_override = int(raw_override)
                if not 1 <= level_override <= 5:
                    raise ValueError
            except ValueError:
                return _err(400, "X-Sovereign-Level must be an integer 1..5",
                            "invalid_request")

        est_tokens = estimate_input_tokens(body)
        tools = body.get("tools") or []
        has_images = _has_images(messages)
        rf = body.get("response_format") or {}
        json_mode = isinstance(rf, dict) and rf.get("type") in ("json_object", "json_schema")
        system_text = "\n".join(_message_text(m) for m in messages
                                if m.get("role") == "system")
        first_user_text = next((_message_text(m) for m in messages
                                if m.get("role") == "user"), "")
        last_user_text = next((_message_text(m) for m in reversed(messages)
                               if m.get("role") == "user"), "")

        scan = scan_messages(messages)
        pii = scan_pii_messages(messages)
        if pii and cfg.pii_detectors:
            scan = ScanResult(sensitive=True,
                              detectors=sorted(set(scan.detectors) | set(pii)))
        data_class = client.default_data_class
        if scan.sensitive and not cfg.sensitivity_log_only:
            data_class = "sensitive"

        classification = await app.state.classifier.classify(
            last_user_text, est_input_tokens=est_tokens, has_images=has_images,
            json_mode=json_mode, alias=alias, level_override=level_override)
        level = classification.level
        task_class = classification.task_class
        explicit_premium = classification.explicit_premium or \
            (explicit_entry is not None and explicit_entry.lane == "premium")

        conv_key = conversation_key(client.id, first_user_text, system_text)
        sticky_entry = app.state.sticky.get(conv_key)

        steering = app.state.governor.steering(
            client.id, client.daily_target_usd, level)
        required_quality = max(
            1, REQUIRED_QUALITY[level] + steering.required_quality_delta)
        premium_permitted = bool(
            client.premium_allowed
            and (level == 5 or explicit_premium)
            and (not steering.premium_explicit_only or explicit_premium))
        paid_off, paid_off_reason = app.state.governor.paid_lanes_off()

        candidates, skipped = build_candidates(
            client=client, level=level, task_class=task_class,
            required_quality=required_quality, est_tokens=est_tokens,
            max_tokens=max_tokens, has_tools=bool(tools),
            data_class=data_class, premium_permitted=premium_permitted,
            paid_off_reason=paid_off_reason,
            premium_only=explicit_premium and premium_permitted)
        if not candidates and level == 5 and required_quality >= 5:
            candidates, skipped2 = build_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=4, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=bool(tools),
                data_class=data_class, premium_permitted=False,
                paid_off_reason=paid_off_reason)
            if candidates:
                skipped = skipped2 + [{"model": "-", "reason": "level5_fallback_quality4"}]
        # v0.11.0 parity with the live path: hold-outs are excluded
        # from the governor narrowing and sticky never re-inserts one
        # (shadow predicts; it does not invalidate the binding).
        _tool_flagged = app.state.toolstats.flagged() if tools else set()

        def _held(c: ModelEntry) -> bool:
            return _held_out_reason(c, task_class, bool(tools),
                                    _tool_flagged) is not None

        if steering.cheapest_quality4_only and len(candidates) > 1:
            exact = [c for c in candidates
                     if _selection_quality(c, task_class, bool(tools)) == 4
                     and not _held(c) and not _resting(app, c)]
            if not exact:
                exact = [c for c in candidates
                         if _selection_quality(c, task_class, bool(tools)) == 4
                         and not _resting(app, c)]
            if not exact and all(_resting(app, c) for c in candidates):
                exact = [c for c in candidates
                         if _selection_quality(c, task_class, bool(tools)) == 4]
            if exact:
                candidates = exact
        policy = operator_policy.effective()
        preferred = operator_policy.preference(policy, client.id, task_class)
        trial = body.get("operator_rule_preview")
        if isinstance(trial, dict) and trial.get("task") in ("*", task_class):
            preferred = trial.get("model")
        operator_policy.prioritize(candidates, preferred,
                                   lambda e: _held(e) or bool(_resting(app, e)),
                                   lambda entry: _selection_quality(entry, task_class, bool(tools)))
        candidates, pin_blocked = apply_pin(
            candidates, explicit_entry, client, data_class, paid_off_reason)
        if pin_blocked:
            skipped.append(pin_blocked)
        if sticky_entry:
            match = next((c for c in candidates if c.id == sticky_entry.model_id), None)
            if match is not None and not _held(match) \
                    and not (_resting(app, match)
                             and not all(_resting(app, c) for c in candidates)):
                candidates.remove(match)
                candidates.insert(0, match)
        # Paid spillway (v0.5.5): shadow must predict what the live
        # path would do — a zero-candidate decision here would be a
        # served paid turn live. Same gate as chat_completions.
        if not candidates and alias != "premium" \
                and explicit_entry is None \
                and not (explicit_premium and premium_permitted):
            spill_candidates, spill_skipped = build_spillway_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=required_quality, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=bool(tools),
                data_class=data_class, paid_off_reason=paid_off_reason,
                premium_permitted=premium_permitted)
            if spill_candidates:
                candidates = spill_candidates
                skipped = skipped + [{"model": "-", "reason": "paid_spillway_pass"}] \
                    + spill_skipped

        first = candidates[0] if candidates else None
        tiered = None
        if cfg.tier_shadow:
            try:
                tiered = tiering.decide(
                    candidates, task_class=task_class, has_tools=bool(tools),
                    has_images=has_images, json_mode=json_mode,
                    quality_fn=_selection_quality, est_tokens=est_tokens,
                    max_tokens=max_tokens,
                    classifier_confidence=float(classification.confidence or 0.0),
                    tool_stats=app.state.tier_tool_stats.get() if tools else None,
                ).to_dict()
            except Exception:  # noqa: BLE001
                tiered = {"error": "tier_shadow_error"}
        return {
            "shadow": True,
            "operator_policy_preview": isinstance(trial, dict),
            "tiered_shadow": tiered,
            "client": client.id,
            "requested_model": requested_model,
            "level": level,
            "task_class": task_class,
            "classifier": {"layer": classification.layer,
                           "confidence": classification.confidence},
            "data_class": data_class,
            "sensitive_detectors": scan.detectors if scan.sensitive else [],
            "estimated_input_tokens": est_tokens,
            "sticky_model": sticky_entry.model_id if sticky_entry else None,
            "premium_permitted": premium_permitted,
            "paid_lanes_off": paid_off_reason or None,
            "would_route_to": (
                {"model": first.id, "lane": first.lane,
                 "provider": first.provider,
                 "estimated_cost_usd": first.estimate_cost(est_tokens, max_tokens // 2)}
                if first else None),
            "candidates": [
                {"model": c.id, "lane": c.lane, "provider": c.provider,
                 "quality": _selection_quality(c, task_class, bool(tools)),
                 "estimated_cost_usd": c.estimate_cost(est_tokens, max_tokens // 2)}
                for c in candidates],
            "skipped": skipped,
        }

    # ------------------------------------------------------------------
    # the main event
    # ------------------------------------------------------------------
    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Any:
        refresh_registry()
        t_start = time.perf_counter()
        client = auth_client(request)
        if client is None:
            return _err(401, "invalid API key", "authentication_error")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "request body must be JSON", "invalid_request")
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list) \
                or not body["messages"]:
            return _err(400, "messages must be a non-empty list", "invalid_request")
        bad_shape = _normalize_chat_body(body)
        if bad_shape is not None:
            return bad_shape

        # Manual killswitch: an operator stop, not a budget refusal.
        if app.state.governor.killswitch_active(client.id):
            return _err(403, f"client {client.id} is stopped by the admin killswitch",
                        "killswitch_active")

        messages: list[dict[str, Any]] = body["messages"]
        requested_model = str(body.get("model") or "auto")
        stream = bool(body.get("stream"))
        max_tokens = int(body.get("max_tokens") or DEFAULT_MAX_TOKENS)

        # ---- normalize: aliases + explicit models ----------------------
        alias = requested_model if requested_model in ALIASES else None
        explicit_entry = app.state.registry.get(requested_model) \
            if alias is None else None
        if explicit_entry is not None and not client.model_allowed(explicit_entry.id):
            return _err(403, "model is excluded for this client", "client_model_excluded")
        if explicit_entry is not None and not client.lane_allowed(explicit_entry.lane):
            return _err(403, f"lane {explicit_entry.lane} is not allowed for "
                             f"client {client.id}", "lane_not_allowed")
        if alias == "premium" and not client.premium_allowed:
            return _err(403, "premium lane is not allowed for this client",
                        "lane_not_allowed")

        level_override: Optional[int] = None
        raw_override = request.headers.get("x-sovereign-level")
        if raw_override:
            try:
                level_override = int(raw_override)
                if not 1 <= level_override <= 5:
                    raise ValueError
            except ValueError:
                return _err(400, "X-Sovereign-Level must be an integer 1..5",
                            "invalid_request")

        # ---- profile ----------------------------------------------------
        est_tokens = estimate_input_tokens(body)
        tools = body.get("tools") or []
        tool_names = [t.get("function", {}).get("name") for t in tools
                      if isinstance(t, dict)]
        has_images = _has_images(messages)
        rf = body.get("response_format") or {}
        json_mode = isinstance(rf, dict) and rf.get("type") in ("json_object", "json_schema")
        system_text = "\n".join(_message_text(m) for m in messages
                                if m.get("role") == "system")
        first_user_text = next((_message_text(m) for m in messages
                                if m.get("role") == "user"), "")
        last_user_text = next((_message_text(m) for m in reversed(messages)
                               if m.get("role") == "user"), "")
        in_tool_loop = bool(messages) and messages[-1].get("role") == "tool"
        # v0.10.5: one detector for telemetry, F2 and the ledger.
        has_tool_error = any(
            m.get("role") == "tool" and _tool_text_has_error(_message_text(m))
            for m in messages[-3:])

        # 413 pre-check: no lane-allowed model can EVER fit -> 413.
        lane_entries = [e for e in app.state.registry.entries
                        if e.enabled and client.lane_allowed(e.lane)]
        if lane_entries and all(
                est_tokens + MIN_OUTPUT_TOKENS > e.context_tokens
                for e in lane_entries):
            return _err(413, "request exceeds the context of every eligible model",
                        "context_length_exceeded",
                        {"estimated_input_tokens": est_tokens})

        # ---- sensitivity scan ------------------------------------------
        scan = scan_messages(messages)
        pii = scan_pii_messages(messages)
        if pii and cfg.pii_detectors:
            scan = ScanResult(sensitive=True,
                              detectors=sorted(set(scan.detectors) | set(pii)))
        data_class = client.default_data_class
        sensitive_active = scan.sensitive and not cfg.sensitivity_log_only
        if sensitive_active:
            data_class = "sensitive"

        # ---- classify ----------------------------------------------------
        t_c0 = time.perf_counter()
        classification = await app.state.classifier.classify(
            last_user_text, est_input_tokens=est_tokens, has_images=has_images,
            json_mode=json_mode, alias=alias, level_override=level_override)
        classify_ms = (time.perf_counter() - t_c0) * 1000
        level = classification.level
        task_class = classification.task_class
        explicit_premium = classification.explicit_premium or \
            (explicit_entry is not None and explicit_entry.lane == "premium")

        # ---- sticky check -------------------------------------------------
        conv_key = conversation_key(client.id, first_user_text, system_text)
        sticky_entry = app.state.sticky.get(conv_key)
        # v0.10.2: judge the previous serve. A tool-loop continuation's
        # trailing tool results are the outcome of the turn the sticky
        # model just served; record that outcome against that model —
        # the production tool-error signal tool-bearing selection now
        # reads (owner ruling 2026-11-27; see toolstats.py). Recorded
        # before the F2 block below can invalidate the binding, uses
        # the F2 trailing-run signal (each continuation judges exactly
        # one serve — the telemetry 3-message window would count a
        # single error twice), and is never on the critical path.
        if in_tool_loop and sticky_entry is not None:
            try:
                app.state.toolstats.record(
                    sticky_entry.model_id, _latest_tool_error(messages))
            except Exception:  # noqa: BLE001 — telemetry never breaks serving
                pass
        # A new user message at a higher level is the only classification
        # reason to abandon the sticky model; tool results never are.
        new_higher_level = bool(
            sticky_entry and not in_tool_loop and level > sticky_entry.level)
        # F2 (v0.9.2): a sticky model whose tool results keep carrying
        # errors is abandoned and not returned to. Tool errors used to
        # never break stickiness, so one bad first pick (e.g. a model
        # that hallucinated tool names) held a whole session or cron run.
        sticky_broken_model = None
        if sticky_entry is not None and in_tool_loop:
            run = app.state.sticky.record_tool_outcome(
                conv_key, _latest_tool_error(messages))
            if run >= TOOL_ERROR_BREAK_AFTER:
                sticky_broken_model = sticky_entry.model_id
                app.state.sticky.avoid(conv_key, sticky_broken_model)
                app.state.sticky.invalidate(conv_key)
                sticky_entry = None
                new_higher_level = False

        # ---- governor steering -------------------------------------------
        steering = app.state.governor.steering(
            client.id, client.daily_target_usd, level)
        required_quality = max(
            1, REQUIRED_QUALITY[level] + steering.required_quality_delta)
        premium_permitted = bool(
            client.premium_allowed
            and (level == 5 or explicit_premium)
            and (not steering.premium_explicit_only or explicit_premium))
        paid_off, paid_off_reason = app.state.governor.paid_lanes_off()

        t_q0 = time.perf_counter()
        candidates, skipped = build_candidates(
            client=client, level=level, task_class=task_class,
            required_quality=required_quality, est_tokens=est_tokens,
            max_tokens=max_tokens, has_tools=bool(tools),
            data_class=data_class, premium_permitted=premium_permitted,
            paid_off_reason=paid_off_reason,
            premium_only=explicit_premium and premium_permitted)
        # Level 5 without premium permission falls back to the best
        # quality-4 model (spec routing table) instead of failing.
        if not candidates and level == 5 and required_quality >= 5:
            candidates, skipped2 = build_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=4, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=bool(tools),
                data_class=data_class, premium_permitted=False,
                paid_off_reason=paid_off_reason)
            if candidates:
                skipped = skipped2 + [{"model": "-", "reason": "level5_fallback_quality4"}]
        # v0.11.0: this turn's quality-first hold-outs (the shared
        # predicate selection used). The governor narrowing must not
        # promote a held-out entry back to the front, and the sticky
        # step below must not resurrect one.
        _tool_flagged = app.state.toolstats.flagged() if tools else set()

        def _held(c: ModelEntry) -> bool:
            return _held_out_reason(c, task_class, bool(tools),
                                    _tool_flagged) is not None

        # Governor: above target, level 4 is held to the cheapest q4.
        if steering.cheapest_quality4_only and len(candidates) > 1:
            exact = [c for c in candidates
                     if _selection_quality(c, task_class, bool(tools)) == 4
                     and not _held(c) and not _resting(app, c)]
            if not exact:
                exact = [c for c in candidates
                         if _selection_quality(c, task_class, bool(tools)) == 4
                         and not _resting(app, c)]
            if not exact and all(_resting(app, c) for c in candidates):
                exact = [c for c in candidates
                         if _selection_quality(c, task_class, bool(tools)) == 4]
            if exact:
                for c in candidates:
                    if c not in exact:
                        skipped.append({"model": c.id,
                                        "reason": "governor_cheapest_quality4_only"})
                candidates = exact
        # Explicit real model name: pin it first when it is eligible.
        # J-1 (2026-11-12): the force-insert respects the two hard
        # boundaries — a disabled entry is never resurrected by a pin,
        # and a pin cannot carry sensitive data past the sensitive wall.
        # F2: drop models this conversation was moved off for repeated
        # tool errors — but never the last candidate left (an avoided
        # model is still better than a 5xx), and an explicit pin below
        # re-inserts its model regardless.
        avoided_models = app.state.sticky.avoided(conv_key)
        if avoided_models:
            kept = [c for c in candidates if c.id not in avoided_models]
            if kept:
                for c in candidates:
                    if c.id in avoided_models:
                        skipped.append({"model": c.id,
                                        "reason": "conversation_tool_errors"})
                candidates = kept
        operator_policy.prioritize(
            candidates, operator_policy.preference(operator_policy.effective(), client.id, task_class),
            lambda e: _held(e) or bool(_resting(app, e)),
            lambda entry: _selection_quality(entry, task_class, bool(tools)))
        candidates, pin_blocked = apply_pin(
            candidates, explicit_entry, client, data_class, paid_off_reason)
        if pin_blocked:
            skipped.append(pin_blocked)
        # Sticky reuse: same model if still eligible and no higher level.
        sticky_used = False
        if sticky_entry and not new_higher_level:
            match = next((c for c in candidates if c.id == sticky_entry.model_id), None)
            if match is not None and _held(match):
                # v0.11.0: sticky can no longer resurrect a held-out
                # entry — the hole that defeated the v0.10.2 demotion
                # (79% of the flagged free-router's agent serves
                # arrived via sticky re-insertion at position 0). The
                # entry stays in the tail, reachable at exhaustion;
                # the binding is invalidated so the next turn selects
                # fresh instead of re-offering it.
                skipped.append({"model": match.id,
                                "reason": "sticky_held_out_quality_first"})
                app.state.sticky.invalidate(conv_key)
            elif match is not None and _resting(app, match) \
                    and not all(_resting(app, c) for c in candidates):
                skipped.append({"model": match.id,
                                "reason": "sticky_circuit_open"})
                app.state.sticky.invalidate(conv_key)
            elif match is not None:
                candidates.remove(match)
                candidates.insert(0, match)
                sticky_used = True
            else:
                # v0.8.2: a cooling sticky entry is already annotated
                # with its precise reason by build_candidates; the
                # generic sticky reason would only duplicate it.
                if not any(s["model"] == sticky_entry.model_id
                           and s["reason"] == "cooldown_stream_abort"
                           for s in skipped):
                    skipped.append({"model": sticky_entry.model_id,
                                    "reason": "sticky_no_longer_eligible"})
                app.state.sticky.invalidate(conv_key)
        queue_ms = (time.perf_counter() - t_q0) * 1000

        # v0.9.1 (F-15): NO alert is raised here anymore. The
        # pre-v0.9.1 block paged sensitive_no_cleared_provider whenever
        # the free-first set held no owner-cleared candidate — a
        # permanently-true condition that fired daily while describing
        # a fallthrough that usually never happened. The alert now
        # fires on outcomes only: note_sensitive_paid_serve at serve
        # time, and the zero-candidate 429 path below.

        record = RouteRecord(
            ts=time.time(), client=client.id, level=level, task_class=task_class,
            classifier_layer=classification.layer,
            classifier_confidence=classification.confidence,
            model=None, lane=None, skipped=skipped, stream=stream,
            sticky=sticky_used, data_class=data_class,
            sensitive_detectors=scan.detectors if scan.sensitive else [],
            sensitive_match_shapes=scan.match_shapes if scan.sensitive else [],
            sidecar_fallback=classification.sidecar_fallback,
            override=("header" if level_override else f"alias:{alias}" if alias else None),
            latency_classify_ms=round(classify_ms, 2),
            latency_queue_ms=round(queue_ms, 2),
            tool_error_next_turn=has_tool_error,
            requested_max_tokens=(
                int(body["max_tokens"]) if body.get("max_tokens")
                else int(body["max_completion_tokens"])
                if body.get("max_completion_tokens") else None),
        )
        if pii and not cfg.pii_detectors:
            record.signals.append("pii_log_only:" + ",".join(pii))
        # v0.10.11: an explicit model pin opts out of attempt-time
        # burst reordering (plain attribute, not a serialized field).
        record.spread_pinned = explicit_entry is not None  # type: ignore[attr-defined]
        fingerprint = telemetry.outcomes.fingerprint(
            client.id, system_text, last_user_text, [n for n in tool_names if n])
        record.repeat_within_60s = telemetry.outcomes.check_and_record(fingerprint)
        if record.repeat_within_60s:
            record.signals.append("repeat_within_60s")
        if has_tool_error:
            record.signals.append("tool_error_next_turn")
        if sticky_broken_model:
            record.signals.append("sticky_broken_tool_errors")

        # Free-first / paid spillway (v0.5.5, owner ruling 2026-11-07):
        # normal selection above is the free-first pass and is
        # unchanged. When it yields ZERO eligible candidates, one
        # spillway pass over paid + premium in cost order may serve
        # the turn instead of a 429 — the generalisation of the
        # v0.5.3 sensitive rescue (same situation, 2026-11-04 bursts;
        # industrialised by the 2026-11-06 hermes triage dead end) to
        # every client and data class. Auto-selection only: explicit
        # premium requests and explicit model pins keep their existing
        # semantics and never spill — the pass is not a premium
        # unlock. Auto-selection includes unknown model strings
        # (neither alias nor registry id): normal selection already
        # serves those as auto, and gating the spillway on
        # ``alias is not None`` is what hard-failed Hermes'
        # zero-eligible sensitive long-context turns on Dec 15–16
        # (v0.15.2, owner order 2026-12-16). The response functions
        # also engage it (via spillway_builder) when free candidates
        # existed but every attempt failed upstream.
        premium_only_mode = explicit_premium and premium_permitted
        spillway_allowed = bool(
            alias != "premium"
            and explicit_entry is None and not premium_only_mode)

        def spillway_builder(exclude_ids: frozenset):
            if not spillway_allowed:
                return [], []
            return build_spillway_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=required_quality, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=bool(tools),
                data_class=data_class, paid_off_reason=paid_off_reason,
                exclude_ids=exclude_ids, premium_permitted=premium_permitted)

        # v0.11.0 quality-first step-up: same auto-path gate as the
        # spillway (alias-based auto-selection only — pins and
        # explicit premium never step up), but the pass itself relaxes
        # nothing (see build_stepup_candidates). The execution walks
        # consult it after FREE_ATTEMPT_LIMIT failed free attempts.
        def stepup_builder(exclude_ids: frozenset):
            if not spillway_allowed:
                return [], []
            return build_stepup_candidates(
                client=client, level=level, task_class=task_class,
                required_quality=required_quality, est_tokens=est_tokens,
                max_tokens=max_tokens, has_tools=bool(tools),
                data_class=data_class, paid_off_reason=paid_off_reason,
                exclude_ids=exclude_ids)

        spillway_reason: Optional[str] = None
        if not candidates:
            spill_candidates, spill_skipped = spillway_builder(frozenset())
            if spill_candidates or spill_skipped:
                skipped.append({"model": "-", "reason": "paid_spillway_pass"})
                skipped.extend(spill_skipped)
            if spill_candidates:
                candidates = spill_candidates
                spillway_reason = SPILLWAY_REASON
                record.signals.append(f"paid_spillway:{spill_candidates[0].id}")

        # v0.10.6 (Job C) SHADOW ONLY: what the per-class tiered policy
        # would pick from this same walled candidate list. Reads the
        # list, never reorders it; any failure folds into a signal.
        if cfg.tier_shadow:
            try:
                record.tier_shadow = tiering.decide(
                    candidates, task_class=task_class, has_tools=bool(tools),
                    has_images=has_images, json_mode=json_mode,
                    quality_fn=_selection_quality, est_tokens=est_tokens,
                    max_tokens=max_tokens,
                    classifier_confidence=float(classification.confidence or 0.0),
                    tool_stats=app.state.tier_tool_stats.get() if tools else None,
                    reason=("pinned" if explicit_entry is not None
                            else "sticky" if sticky_used
                            else "spillway" if spillway_reason else ""),
                ).to_dict()
            except Exception:  # noqa: BLE001 — shadow never breaks serving
                record.signals.append("tier_shadow_error")

        if not candidates:
            # v0.15.2 honest error (owner order 2026-12-16): zero
            # candidates after the spillway pass is usually an
            # ELIGIBILITY outcome — sensitivity wall, context fit,
            # quality floor, disabled/excluded entries — with nothing
            # rate-limited and nothing attempted. Calling that
            # "rate-limited" sent the owner chasing a limit that did
            # not exist (Dec 15–16). Only when a provider rate limit
            # is among the binding skip reasons does the spec 429
            # contract apply; otherwise 503 no_eligible_model, no
            # Retry-After (an immediate retry cannot change
            # eligibility).
            rate_limited = any(
                s["reason"].startswith("rate_limited") for s in skipped)
            if data_class == "sensitive":
                # F-15 (v0.9.1) outcome alert: a sensitive request
                # that finds no candidate at all is a real event —
                # the wall plus provider limits left nothing eligible.
                app.state.store.add_alert(
                    "sensitive_no_cleared_provider", client.id,
                    f"sensitive_no_candidate:{client.id}",
                    f"Client {client.id}: sensitive request found NO "
                    "candidate at all — the sensitive wall, context/"
                    "quality constraints and provider limits left "
                    "nothing eligible. (F-15: this alert fires on the "
                    "outcome, not on the empty clearance list.)")
            record.upstream_failure = True
            if rate_limited:
                record.status = 429
                telemetry.write(record)
                return _err(429, "all candidate models are rate-limited or unavailable",
                            "rate_limited",
                            {"skipped": skipped, "level": level, "task_class": task_class},
                            headers={"Retry-After": "60"})
            record.status = 503
            telemetry.write(record)
            return _err(503, "no eligible model for this turn's "
                        "sensitivity, context and quality constraints "
                        "(nothing was rate-limited; see skipped reasons)",
                        "no_eligible_model",
                        {"skipped": skipped, "level": level, "task_class": task_class})

        # Estimated cost recorded pre-call (governor), corrected post-call.
        first = candidates[0]
        est_cost = first.estimate_cost(est_tokens, max_tokens // 2)
        record.cost_estimate_usd = est_cost
        app.state.store.record_usage(UsageEvent(
            ts=time.time(), client_id=client.id, provider=first.provider,
            model_id=first.id, lane=first.lane, level=level,
            task_class=task_class, input_tokens=est_tokens,
            output_tokens=max_tokens // 2, cached_tokens=0,
            cost_usd=est_cost, estimated=True, data_class=data_class))

        if stream:
            return await _stream_response(
                app=app, cfg=cfg, body=body, candidates=candidates,
                record=record, client=client, conv_key=conv_key, level=level,
                task_class=task_class, est_tokens=est_tokens, tools=tools,
                json_mode=json_mode, skipped=skipped,
                call_upstream=call_upstream, upstream_body=upstream_body,
                t_start=t_start, spillway_reason=spillway_reason,
                spillway_builder=spillway_builder,
                stepup_builder=stepup_builder)
        return await _json_response(
            app=app, body=body, candidates=candidates, record=record,
            client=client, conv_key=conv_key, level=level,
            task_class=task_class, est_tokens=est_tokens, tools=tools,
            json_mode=json_mode, skipped=skipped,
            call_upstream=call_upstream, upstream_body=upstream_body,
            t_start=t_start, spillway_reason=spillway_reason,
            spillway_builder=spillway_builder,
            stepup_builder=stepup_builder)

    return app


# ======================================================================
# non-streaming execution with failover + validation escalation
# ======================================================================
def _resting(app: FastAPI, entry: ModelEntry) -> Optional[str]:
    """Scope resting this entry after errors, or None (J-2)."""
    if not app.state.cfg.breaker_enforce:
        return None
    return app.state.demotions.resting_scope(entry, time.time())


def _rest_to_back(app: FastAPI, candidates: list[ModelEntry],
                  skipped: list[dict[str, str]]) -> list[ModelEntry]:
    """J-2: reorder, never remove. Healthy entries keep their order;
    resting ones go behind them, so the list can never become empty.
    Resting free/paid entries stay ahead of healthy premium ones:
    errors alone must not push a turn to premium."""
    resting = {e.id: s for e in candidates if (s := _resting(app, e))}
    if not resting:
        return candidates
    healthy = [e for e in candidates if e.id not in resting]
    back = [e for e in candidates
            if e.id in resting and e.lane != "premium"]
    back_premium = [e for e in candidates
                    if e.id in resting and e.lane == "premium"]
    cut = next((i for i, e in enumerate(healthy) if e.lane == "premium"),
               len(healthy))
    for e in candidates:
        if e.id in resting:
            skipped.append({"model": e.id,
                            "reason": f"circuit_open:{resting[e.id]}"})
    if not healthy:
        skipped.append({"model": candidates[0].id,
                        "reason": "circuit_bypassed_only_candidate"})
    return healthy[:cut] + back + healthy[cut:] + back_premium


def _record_attempt(app: FastAPI, record: RouteRecord, client: ClientPolicy,
                    entry: ModelEntry, *, outcome: str,
                    status: Optional[int] = None, body_text: str = "",
                    headers: Any = None, transport: bool = False,
                    units: float = 0.0,
                    truncated_tool_call: bool = False,
                    length_finish: bool = False,
                    length_no_content: bool = False,
                    usage: Any = None,
                    hang: bool = False,
                    hang_elapsed_ms: Optional[float] = None,
                    slow: bool = False,
                    slow_elapsed_ms: Optional[float] = None,
                    slow_tokens: Optional[int] = None) -> None:
    """Write one attempt to the pool ledger (v0.8.0, aspect E).

    Every upstream attempt lands here exactly once: failures are
    classified into the taxonomy (class + scope), the observe-only
    demotion tracker computes its would_demote annotations, and the
    attempt row + annotations are persisted (annotations also ride on
    the turn's route record). The ledger is observability, never on
    the critical path: a ledger failure must not break serving, so
    errors fold into a route-record signal instead of raising.
    Selection reads the tracker through _resting (v0.15.0, J-2).
    v0.10.11: a 429/503 also starts the short per-model burst cooldown
    (spread.py) - a per-process ordering hint, not a demotion.
    """
    if outcome == "failed" and status is not None:
        try:
            app.state.spreader.note_status(entry.id, status, headers)
        except Exception:  # noqa: BLE001 - a hint must never break serving
            pass
    try:
        pool = pool_for(entry)
        failure = None
        if outcome == "failed" and hang:
            # v0.12.0 (issue #35): the gateway's own TTFT cutoff
            # aborted this attempt — the upstream produced no status
            # and no body, so there is nothing for classify_failure
            # to classify; the hang class is assigned directly.
            failure = classify_hang(entry)
        elif outcome == "failed" and slow:
            # v0.13.0 (issue #35 follow-up): the gateway's own
            # slow-response cutoff aborted this attempt — the
            # upstream produced tokens, just at a crawl, so there is
            # no status for classify_failure to classify; the slow
            # class is assigned directly.
            failure = classify_slow(entry)
        elif outcome == "failed":
            failure = classify_failure(
                entry=entry, status=status, body_text=body_text[:2000],
                headers=headers, transport=transport)
        elif length_no_content:
            # v0.15.4: empty-at-length — hidden-reasoning budget
            # burn. Model-scope demotion telemetry, not tool-gated
            # (the n8n small-budget class is plain chat). Before
            # this the failed attempt observed as a success and
            # repeat offenders were never rested.
            failure = classify_length_no_content(entry)
        elif length_finish:
            # v0.15.3: tool-bearing serve cut at the output cap
            # (finish_reason=length, no truncated tool call — e.g. a
            # repetition loop). Model-scope demotion telemetry, same
            # shape as truncated_tool_call (Nov 27 policy).
            failure = classify_length_finish(entry)
        elif truncated_tool_call:
            # v0.8.2: the response WAS received (outcome stays
            # "served"), but finish_reason=length cut it mid-tool-call
            # — the F-09 ledger gap. The class rides the attempt row
            # (and the observe-only demotion annotation) so the defect
            # is countable instead of masquerading as a clean serve.
            failure = classify_truncated_tool_call(entry)
        annotations = app.state.demotions.observe(
            entry=entry, failure=failure, now=time.time(), units=units)
        # Borrowed per-attempt contract (2026-11-24): the attempt's
        # ordinal within the turn rides on the route record as a plain
        # attribute (not a serialized field — routes.jsonl is unchanged);
        # provider-reported cost / reasoning tokens come from the
        # attempt's own usage object when the upstream sent one.
        depth = getattr(record, "attempt_ordinal", 0)
        record.attempt_ordinal = depth + 1  # type: ignore[attr-defined]
        p_cost, r_tokens = _attempt_usage_extras(usage)
        err_body = body_text
        if outcome == "failed" and hang and not err_body:
            # Issue #35 spec: the hang row carries the model (the
            # row's model_id), the cutoff and the elapsed ms. A hang
            # has no upstream body to store, so the gateway's own
            # diagnostic rides the error_body field instead.
            err_body = (
                f"ttft_timeout: no first token within "
                f"{app.state.cfg.ttft_cutoff_s:.0f}s cutoff "
                f"(elapsed {hang_elapsed_ms:.0f} ms)"
                if hang_elapsed_ms is not None else
                "ttft_timeout: no first token within cutoff")
        if outcome == "failed" and slow and not err_body:
            # Same spec shape as the hang row: the slow row carries
            # the budget, the rate floor and the elapsed ms, plus
            # the estimated tokens produced before the abort.
            err_body = (
                f"slow_response: generation below "
                f"{app.state.cfg.slow_response_min_rate_tps:.0f} tok/s "
                f"floor past {app.state.cfg.slow_response_budget_s:.0f}s "
                f"budget (elapsed {slow_elapsed_ms:.0f} ms, "
                f"~{slow_tokens} tokens produced)"
                if slow_elapsed_ms is not None else
                "slow_response: generation below rate floor past budget")
        app.state.store.record_attempt(AttemptEvent(
            ts=time.time(), client_id=client.id, provider=entry.provider,
            model_id=entry.id, pool_id=pool.id, outcome=outcome,
            status=status,
            failure_class=failure.failure_class if failure else None,
            scope=failure.scope if failure else None,
            scope_target=failure.target if failure else None,
            would_demote=json.dumps(annotations) if annotations else None,
            fallback_depth=depth, provider_cost_usd=p_cost,
            reasoning_tokens=r_tokens,
            error_body=_scrub_error_body(err_body)
            if outcome == "failed" else None))
        seen = {(a["scope"], a["target"]) for a in record.would_demote}
        for ann in annotations:
            if (ann["scope"], ann["target"]) not in seen:
                record.would_demote.append(ann)
    except Exception:  # noqa: BLE001 — observability never breaks serving
        record.signals.append("attempt_ledger_error")


def _spread_tier_key(e: ModelEntry) -> int:
    """Attempt-time tier key (v0.10.11): free / paid / premium."""
    return tier_of(e.lane)


class _DepthBudget:
    """Per-turn upstream-attempt budget (v0.10.5, Job B).

    ``calls`` counts every upstream call the turn makes. ``exhausted``
    stops the turn at ``cap``. ``reserve_reached`` tells the free-first
    pass to hand over to the paid spillway once only
    SPILLWAY_RESERVED_ATTEMPTS calls are left, so a congested free pool
    cannot use the whole budget; if no spillway candidate exists the
    first pass simply continues up to the cap."""

    def __init__(self, cap: int) -> None:
        self.cap = max(1, int(cap))
        self.calls = 0
        self.early_probe_done = False
        self.final_rung_extended = False

    def exhausted(self) -> bool:
        return self.calls >= self.cap

    def reserve_reached(self) -> bool:
        reserve = SPILLWAY_RESERVED_ATTEMPTS if self.cap > SPILLWAY_RESERVED_ATTEMPTS else 0
        return reserve > 0 and self.calls >= self.cap - reserve


def _keep_premium_skips(skipped: list[dict[str, str]],
                        extra_skipped: list[dict[str, str]]) -> None:
    """An empty spillway pass discards its skip list, but the v0.10.5
    premium-not-required decision must stay visible on the route row."""
    seen = {(s.get("model"), s.get("reason")) for s in skipped}
    for s in extra_skipped:
        if s.get("reason") == PREMIUM_NOT_REQUIRED_REASON and \
                (s.get("model"), s.get("reason")) not in seen:
            skipped.append(s)
            seen.add((s.get("model"), s.get("reason")))


def _note_depth_cap(record: RouteRecord, skipped: list[dict[str, str]],
                    budget: "_DepthBudget") -> None:
    sig = f"{DEPTH_CAP_REASON}:{budget.cap}"
    if sig not in record.signals:
        record.signals.append(sig)
        skipped.append({"model": "-", "reason": DEPTH_CAP_REASON})


def _try_final_rung_extension(budget: "_DepthBudget",
                              candidates: list[ModelEntry], idx: int,
                              attempted: set[str], record: RouteRecord,
                              skipped: list[dict[str, str]]) -> bool:
    """Never-dead-end cascade (v0.15.2): the depth cap must not cut
    the cascade one step short of its final rung. When the budget
    is exhausted but an unattempted premium or sensitivity-excluded
    candidate remains in the list, grant exactly one extension
    attempt and move that candidate to the front of the remainder.
    Ordinary candidates never earn the extension."""
    if budget.final_rung_extended:
        return False
    for pos in range(idx, len(candidates)):
        entry = candidates[pos]
        if entry.id in attempted:
            continue
        if entry.lane == "premium" or entry.spillway_sensitive_excluded:
            candidates.insert(idx, candidates.pop(pos))
            budget.cap += 1
            budget.final_rung_extended = True
            record.signals.append(f"final_rung_budget_extension:{entry.id}")
            skipped.append({"model": entry.id,
                            "reason": "final_rung_budget_extension"})
            return True
    return False


async def _json_response(*, app: FastAPI, body: dict[str, Any],
                         candidates: list[ModelEntry], record: RouteRecord,
                         client: ClientPolicy, conv_key: str, level: int,
                         task_class: str, est_tokens: int,
                         tools: list[dict[str, Any]], json_mode: bool,
                         skipped: list[dict[str, str]],
                         call_upstream: Any, upstream_body: Any,
                         t_start: float,
                         spillway_reason: Optional[str] = None,
                         spillway_builder: Any = None,
                         stepup_builder: Any = None) -> Any:
    telemetry: Telemetry = app.state.telemetry
    escalated = False
    last_failures: list[str] = []
    retried_same: set[int] = set()
    budget_override: Optional[int] = None
    attempted: set[str] = set()
    # The paid spillway engages at most once per turn: either the
    # caller adopted its list at selection time (spillway_reason
    # already set), or it engages in the loop guard below when every
    # first-pass candidate failed upstream (v0.5.5).
    spillway_engaged = spillway_reason is not None
    budget = _DepthBudget(app.state.cfg.max_upstream_attempts)
    # v0.11.0 quality-first walk state: failed free-lane attempts (the
    # step-up bound), request-local scope burns (the scope breaker),
    # the burned-but-untried last-resort list, and the step-up marker.
    free_failures = 0
    burned: set = set()
    burned_fallback: list[ModelEntry] = []
    stepup_done = False
    stepup_reason: Optional[str] = None

    def _advance(pos: int) -> int:
        """Move past a failed attempt, stepping over candidates in
        burned scopes (annotated; collected as the last-resort
        fallback). Runs ONLY on failure-advance paths — the same-model
        validation retry continues without advancing, so its target
        can never be stepped over."""
        pos += 1
        while pos < len(candidates):
            e = candidates[pos]
            if e.id in attempted:
                pos += 1
                continue
            target = _burned_target(e, burned)
            if target is None:
                break
            skipped.append({"model": e.id,
                            "reason": f"scope_burned:{target}"})
            if e not in burned_fallback:
                burned_fallback.append(e)
            pos += 1
        return pos

    def _next_idx(pos: int) -> int:
        """Advance after a failed attempt, applying the quality-first
        step-up first when the free-attempt bound is reached: the
        paid segment (already in the list, or built by the step-up
        pass) is spliced ahead of the remaining free candidates,
        which stay as fallback behind it — a reorder, not a leap."""
        nonlocal stepup_done, stepup_reason
        if not stepup_done and stepup_builder is not None \
                and free_failures >= FREE_ATTEMPT_LIMIT:
            stepup_done = True
            rest = [c for c in candidates[pos + 1:]
                    if c.id not in attempted]
            paid_seg = [c for c in rest if c.lane == "paid"
                        and not _resting(app, c)]
            others = [c for c in rest if c not in paid_seg]
            if not paid_seg:
                extra, extra_skipped = stepup_builder(
                    frozenset(attempted))
                skipped.extend(extra_skipped)
                paid_seg = [c for c in extra
                            if not _resting(app, c)]
            if paid_seg:
                candidates[pos + 1:] = paid_seg + [
                    c for c in others if c not in paid_seg]
                stepup_reason = STEPUP_REASON
                retried_same.clear()
        return _advance(pos)
    # v0.10.11: attempt-time burst reorder is off for an explicit pin
    # (the caller asked for that model first).
    spread_ok = not getattr(record, "spread_pinned", False)
    idx = 0
    while True:
        if budget.exhausted() and not _try_final_rung_extension(
                budget, candidates, idx, attempted, record, skipped):
            _note_depth_cap(record, skipped, budget)
            break
        early = (idx < len(candidates) and spillway_builder is not None
                 and not spillway_engaged and not budget.early_probe_done
                 and budget.reserve_reached())
        if idx >= len(candidates) or early:
            if early:
                budget.early_probe_done = True
            if spillway_builder is not None and not spillway_engaged:
                extra, extra_skipped = spillway_builder(frozenset(attempted))
                if extra:
                    if early:
                        record.signals.append(
                            f"fallback_depth_reserve_spillway:{budget.calls}")
                    spillway_engaged = True
                    spillway_reason = SPILLWAY_REASON
                    skipped.append({"model": "-", "reason": "paid_spillway_pass"})
                    skipped.extend(extra_skipped)
                    record.signals.append(f"paid_spillway:{extra[0].id}")
                    candidates = extra
                    idx = 0
                    retried_same = set()
                    budget_override = None
                    continue
                _keep_premium_skips(skipped, extra_skipped)
            if not early:
                # v0.11.0 scope breaker, last resort: burned-but-
                # untried candidates return AFTER the spillway — the
                # burn never kills a turn by itself.
                restorable = [e for e in burned_fallback
                              if e.id not in attempted]
                burned_fallback = []
                if restorable:
                    skipped.append({
                        "model": restorable[0].id,
                        "reason": "scope_burn_bypassed_only_candidate"})
                    candidates = restorable
                    idx = 0
                    retried_same = set()
                    budget_override = None
                    continue
                break
        if spread_ok and idx not in retried_same:
            moved_back = app.state.spreader.promote_uncooled(
                candidates, idx,
                lambda e: (_spread_tier_key(e), bool(_resting(app, e))),
                attempted)
            if moved_back:
                record.signals.append(f"burst_cooldown_reordered:{moved_back}")
        entry = candidates[idx]
        attempted.add(entry.id)
        if app.state.cfg.breaker_enforce:
            app.state.demotions.claim_probe(entry, time.time())
        payload = upstream_body(body, entry, est_tokens, stream=False,
                                max_tokens_override=budget_override)
        budget_override = None
        budget.calls += 1
        t_u0 = time.perf_counter()
        app.state.spreader.acquire(entry.id)
        resp = None
        hang = False
        try:
            try:
                # v0.12.0 (issue #35): the TTFT cutoff bounds the wait
                # for the response — a silent upstream is aborted
                # here instead of holding the turn for the transport's
                # flat 120 s read timeout (or longer, if it dribbles).
                # wait_for's bare TimeoutError is the cutoff firing;
                # httpx's own timeout types are NOT TimeoutError
                # subclasses and keep the transport branch below.
                resp = await asyncio.wait_for(
                    call_upstream(entry, payload),
                    timeout=app.state.cfg.ttft_cutoff_s)
            except TimeoutError:
                hang = True
            finally:
                _conc = app.state.spreader.inflight.get(entry.id, 0)
                app.state.spreader.release(entry.id)
            if resp is not None and resp.status_code < 400:
                app.state.spreader.note_ok(entry.id, _conc)
        except (httpx.TimeoutException, httpx.TransportError):
            record.latency_upstream_ms += (time.perf_counter() - t_u0) * 1000
            skipped.append({"model": entry.id, "reason": "upstream_unreachable"})
            _record_attempt(app, record, client, entry,
                            outcome="failed", transport=True)
            if record.sticky:
                app.state.sticky.invalidate(conv_key)
            # Transport failures classify model-scope: they count
            # toward the step-up bound but burn no scope (v0.11.0).
            if entry.lane in FREE_LANES:
                free_failures += 1
            idx = _next_idx(idx)
            continue
        if hang:
            # v0.12.0 (issue #35): the hang is its own failure class,
            # failed over exactly like an error — the same model is
            # never retried within the request (attempted-set +
            # advance), and the class feeds the demotion tracker via
            # _record_attempt the way congested does. Model scope:
            # counts toward the step-up bound, burns no scope.
            elapsed_ms = (time.perf_counter() - t_u0) * 1000
            record.latency_upstream_ms += elapsed_ms
            skipped.append({"model": entry.id, "reason": "upstream_hang"})
            record.signals.append(f"upstream_hang:{entry.id}")
            _record_attempt(app, record, client, entry,
                            outcome="failed", hang=True,
                            hang_elapsed_ms=elapsed_ms)
            if record.sticky:
                app.state.sticky.invalidate(conv_key)
            if entry.lane in FREE_LANES:
                free_failures += 1
            idx = _next_idx(idx)
            continue
        record.latency_upstream_ms += (time.perf_counter() - t_u0) * 1000
        if resp.status_code in FAILOVER_STATUSES or resp.status_code >= 400:
            skipped.append({"model": entry.id,
                            "reason": f"upstream_{resp.status_code}"})
            _record_attempt(app, record, client, entry,
                            outcome="failed", status=resp.status_code,
                            body_text=resp.text, headers=resp.headers)
            # v0.11.0 scope breaker: a pool/account-shaped failure
            # burns its scope for the rest of this request.
            _burn_key = _scope_burn_key(classify_failure(
                entry=entry, status=resp.status_code,
                body_text=resp.text, headers=resp.headers))
            if _burn_key:
                burned.add(_burn_key)
            if entry.lane in FREE_LANES:
                free_failures += 1
            if resp.status_code in DEAD_LANE_STATUSES:
                note_lane_dead(app, entry, f"upstream_{resp.status_code}")
            if record.sticky:
                app.state.sticky.invalidate(conv_key)
            idx = _next_idx(idx)
            continue
        try:
            data = resp.json()
        except ValueError:
            skipped.append({"model": entry.id, "reason": "upstream_bad_json"})
            _record_attempt(app, record, client, entry,
                            outcome="failed", status=resp.status_code)
            if entry.lane in FREE_LANES:
                free_failures += 1
            idx = _next_idx(idx)
            continue

        # v0.8.2: budget-truncated mid-tool-call (F-09 ledger gap).
        _choice0 = (data.get("choices") or [{}])[0]
        _msg0 = _choice0.get("message") or {}
        truncated_tc = _choice0.get("finish_reason") == "length" \
            and bool(_msg0.get("tool_calls"))

        failures = validate_response(data, tools=tools or None, json_mode=json_mode)
        if failures and not escalated:
            if "length_no_content" in failures \
                    and idx not in retried_same:
                # Models can spend the entire output budget on
                # hidden reasoning and return finish_reason=length with
                # no visible content (burn-in 2026-11-03: this was the
                # dominant plain-traffic failure on groq/gpt-oss-120b and
                # drove escalations to 9.1% vs the <8% target). One retry
                # of the SAME model with a doubled budget clears most of
                # these and is cheaper than escalating; it is not counted
                # as an escalation. A second length failure falls through
                # to the normal escalation below. v0.15.4: the retry no
                # longer requires the registry `reasoning` flag —
                # empty-at-length IS reasoning burn whatever the flag
                # says, and flag gaps on Dec 16-enabled entries (top
                # offender openrouter/nemotron-3.5-lightning-free, 55
                # of 127 n8n rows Dec 18-22) meant no retry at all.
                retried_same.add(idx)
                current = payload.get("max_completion_tokens") \
                    or payload.get("max_tokens") or DEFAULT_MAX_TOKENS
                budget_override = int(current) * 2
                record.signals.append(
                    f"same_model_retry:{entry.id}:length_no_content")
                _r_in, _r_out, _, _ = _usage_from_response(
                    data, est_tokens, entry)
                _record_attempt(app, record, client, entry,
                                outcome="served", units=_r_in + _r_out,
                                truncated_tool_call=truncated_tc,
                                length_no_content=True,
                                usage=data.get("usage")
                                or data.get("usageMetadata"))
                continue
            # Escalate once: next candidate at quality+1 (spec). Fallback
            # (found by live E2E, 2026-11-02): when no candidate reaches
            # quality+1 — e.g. a level-1 chat where the best lane-allowed
            # model is already quality 4 — retry the next candidate at
            # >= current quality instead of serving a known-invalid
            # answer; a different model rarely fails the same way.
            entry_q = _selection_quality(entry, task_class, bool(tools))
            target_q = entry_q + 1
            esc_idx = next(
                (j for j in range(idx + 1, len(candidates))
                 if _selection_quality(candidates[j], task_class,
                                       bool(tools)) >= target_q),
                None)
            if esc_idx is None:
                esc_idx = next(
                    (j for j in range(idx + 1, len(candidates))
                     if _selection_quality(candidates[j], task_class,
                                           bool(tools)) >= entry_q),
                    None)
            if esc_idx is not None:
                escalated = True
                last_failures = failures
                skipped.append({"model": entry.id,
                                "reason": "validation_failed:" + ",".join(failures)})
                _r_in, _r_out, _, _ = _usage_from_response(
                    data, est_tokens, entry)
                _record_attempt(app, record, client, entry,
                                outcome="served", units=_r_in + _r_out,
                                truncated_tool_call=truncated_tc,
                                length_no_content=(
                                    "length_no_content" in failures),
                                usage=data.get("usage")
                                or data.get("usageMetadata"))
                idx = esc_idx
                continue
            # No stronger candidate: return the answer we have, logged.
            record.signals.append("validation_failed_no_escalation:" + ",".join(failures))

        in_tok, out_tok, cached, cost = _usage_from_response(data, est_tokens, entry)
        record.model = entry.id
        record.lane = entry.lane
        # A spillway serve is recorded as an escalation with its
        # distinct reason even though the local validation machine
        # never fired; validation-escalation failures from the same
        # turn stay in front of it when both somehow apply. A paid
        # serve reached via the v0.11.0 free-attempt step-up records
        # its own distinct reason the same way (a stepped-over free
        # serve does not — the step-up never fired for it).
        stepup_served = stepup_reason is not None and entry.lane == "paid"
        record.escalated = escalated or spillway_reason is not None \
            or stepup_served
        reasons = list(last_failures) if escalated else []
        if spillway_reason and spillway_reason not in reasons:
            reasons.append(spillway_reason)
        if stepup_served and stepup_reason not in reasons:
            reasons.append(stepup_reason)
            record.signals.append(f"paid_stepup:{entry.id}")
        record.escalation_reasons = reasons
        record.input_tokens, record.output_tokens = in_tok, out_tok
        record.cached_tokens, record.cost_usd = cached, cost
        record.status = 200
        record.latency_upstream_ms = round(record.latency_upstream_ms, 2)
        app.state.store.record_usage(UsageEvent(
            ts=time.time(), client_id=client.id, provider=entry.provider,
            model_id=entry.id, lane=entry.lane, level=level,
            task_class=task_class, input_tokens=in_tok, output_tokens=out_tok,
            cached_tokens=cached, cost_usd=cost, estimated=False,
            data_class=record.data_class))
        _record_attempt(app, record, client, entry,
                        outcome="served", units=in_tok + out_tok,
                        truncated_tool_call=truncated_tc,
                        length_no_content=(
                            "length_no_content" in failures),
                        length_finish=bool(tools) and not truncated_tc
                        and _choice0.get("finish_reason") == "length",
                        usage=data.get("usage") or data.get("usageMetadata"))
        note_sensitive_paid_serve(app, record, client, entry, cost)
        record.finish_reason = _choice0.get("finish_reason")
        if record.finish_reason == "length":
            # v0.15.3: cap-out breaks stickiness — next call re-selects
            # instead of holding a looping model for the session.
            app.state.sticky.invalidate(conv_key)
            if not (_msg0.get("content") or _msg0.get("tool_calls")):
                app.state.sticky.avoid(conv_key, entry.id)
            record.signals.append(f"sticky_broken_length_finish:{entry.id}")
        else:
            app.state.sticky.set(conv_key, entry.id, level)
        app.state.governor.evaluate_alerts(
            app.state.clients.clients,
            {e.provider: e.spend_alert_usd for e in app.state.registry.entries
             if e.spend_alert_usd is not None},
            sensitive_cleared_entries=sum(
                1 for e in app.state.registry.entries if e.sensitive_cleared))
        telemetry.write(record)
        return JSONResponse(
            data, status_code=200,
            headers=_route_headers(entry, level, task_class,
                                   record.cost_estimate_usd, record.escalated))

    record.status = 429
    record.upstream_failure = True
    record.escalated = escalated or spillway_reason is not None \
        or stepup_reason is not None
    reasons = list(last_failures) if escalated else []
    if spillway_reason and spillway_reason not in reasons:
        reasons.append(spillway_reason)
    if stepup_reason and stepup_reason not in reasons:
        reasons.append(stepup_reason)
    record.escalation_reasons = reasons
    telemetry.write(record)
    return _err(429, "all candidate models are rate-limited or failing",
                "rate_limited",
                {"skipped": skipped, "level": level, "task_class": task_class},
                headers={"Retry-After": "60"})


# ======================================================================
# streaming execution: tool calls buffered + validated before commit;
# text commits at the first content chunk (spec streaming rule).
# ======================================================================
async def _stream_response(*, app: FastAPI, cfg: GatewayConfig,
                           body: dict[str, Any], candidates: list[ModelEntry],
                           record: RouteRecord, client: ClientPolicy,
                           conv_key: str, level: int, task_class: str,
                           est_tokens: int, tools: list[dict[str, Any]],
                           json_mode: bool, skipped: list[dict[str, str]],
                           call_upstream: Any, upstream_body: Any,
                           t_start: float,
                           spillway_reason: Optional[str] = None,
                           spillway_builder: Any = None,
                           stepup_builder: Any = None) -> Any:
    telemetry: Telemetry = app.state.telemetry
    first = candidates[0]
    headers = _route_headers(first, level, task_class,
                             record.cost_estimate_usd, False)
    http: httpx.AsyncClient = app.state.http

    inflight_held: list[str] = []
    spread_ok = not getattr(record, "spread_pinned", False)

    def _release_held() -> None:
        while inflight_held:
            app.state.spreader.release(inflight_held.pop())

    async def produce() -> AsyncIterator[str]:
        # v0.10.11: in-flight counters are released per attempt (top of
        # the loop) and, whatever happens, when the stream ends.
        try:
            async for item in _produce():
                yield item
        finally:
            _release_held()

    async def _produce() -> AsyncIterator[str]:
        nonlocal candidates, spillway_reason
        escalated = False
        if spillway_reason is not None:
            # Selection-time spillway (v0.5.5): the row must show the
            # fallthrough even though the streaming validation machine
            # never fired. A later tool-call escalation overwrites
            # these reasons with its own, as before.
            record.escalation_reasons = [spillway_reason]
        attempted: set[str] = set()
        # Engages at most once per turn (see _json_response).
        spillway_engaged = spillway_reason is not None
        budget = _DepthBudget(app.state.cfg.max_upstream_attempts)
        idx = 0
        finalized = False
        # v0.11.0 quality-first walk state — mirrors _json_response.
        free_failures = 0
        burned: set = set()
        burned_fallback: list[ModelEntry] = []
        stepup_done = False
        stepup_reason: Optional[str] = None

        def _advance(pos: int) -> int:
            pos += 1
            while pos < len(candidates):
                e = candidates[pos]
                if e.id in attempted:
                    pos += 1
                    continue
                target = _burned_target(e, burned)
                if target is None:
                    break
                skipped.append({"model": e.id,
                                "reason": f"scope_burned:{target}"})
                if e not in burned_fallback:
                    burned_fallback.append(e)
                pos += 1
            return pos

        def _next_idx(pos: int) -> int:
            nonlocal stepup_done, stepup_reason
            if not stepup_done and stepup_builder is not None \
                    and free_failures >= FREE_ATTEMPT_LIMIT:
                stepup_done = True
                rest = [c for c in candidates[pos + 1:]
                        if c.id not in attempted]
                paid_seg = [c for c in rest if c.lane == "paid"
                            and not _resting(app, c)]
                others = [c for c in rest if c not in paid_seg]
                if not paid_seg:
                    extra, extra_skipped = stepup_builder(
                        frozenset(attempted))
                    skipped.extend(extra_skipped)
                    paid_seg = [c for c in extra
                                if not _resting(app, c)]
                if paid_seg:
                    candidates[pos + 1:] = paid_seg + [
                        c for c in others if c not in paid_seg]
                    stepup_reason = STEPUP_REASON
            return _advance(pos)

        def _escalated_for(e: ModelEntry) -> bool:
            su = stepup_reason is not None and e.lane == "paid"
            if su and STEPUP_REASON not in record.escalation_reasons:
                record.escalation_reasons = [
                    *record.escalation_reasons, STEPUP_REASON]
                record.signals.append(f"paid_stepup:{e.id}")
            return escalated or spillway_reason is not None or su
        while True:
            _release_held()
            if budget.exhausted() and not _try_final_rung_extension(
                    budget, candidates, idx, attempted, record, skipped):
                _note_depth_cap(record, skipped, budget)
                break
            early = (idx < len(candidates) and spillway_builder is not None
                     and not spillway_engaged and not budget.early_probe_done
                     and budget.reserve_reached())
            if idx >= len(candidates) or early:
                # Every candidate failed upstream (or the v0.10.5 depth
                # reserve is reached): engage the paid spillway once
                # rather than ending the stream in a 429 (v0.5.5;
                # mirrors the JSON path's loop guard).
                if early:
                    budget.early_probe_done = True
                if spillway_builder is not None and not spillway_engaged:
                    extra, extra_skipped = spillway_builder(
                        frozenset(attempted))
                    if extra:
                        if early:
                            record.signals.append(
                                f"fallback_depth_reserve_spillway:{budget.calls}")
                        spillway_engaged = True
                        spillway_reason = SPILLWAY_REASON
                        if SPILLWAY_REASON not in record.escalation_reasons:
                            record.escalation_reasons = [
                                *record.escalation_reasons, SPILLWAY_REASON]
                        record.signals.append(
                            f"paid_spillway:{extra[0].id}")
                        skipped.append({"model": "-",
                                        "reason": "paid_spillway_pass"})
                        skipped.extend(extra_skipped)
                        candidates = extra
                        idx = 0
                        continue
                    _keep_premium_skips(skipped, extra_skipped)
                if not early:
                    # v0.11.0 scope breaker last resort (mirrors the
                    # JSON path): burned-but-untried candidates return
                    # after the spillway.
                    restorable = [e for e in burned_fallback
                                  if e.id not in attempted]
                    burned_fallback = []
                    if restorable:
                        skipped.append({
                            "model": restorable[0].id,
                            "reason": "scope_burn_bypassed_only_candidate"})
                        candidates = restorable
                        idx = 0
                        continue
                    break
            if spread_ok:
                moved_back = app.state.spreader.promote_uncooled(
                    candidates, idx,
                    lambda e: (_spread_tier_key(e), bool(_resting(app, e))),
                    attempted)
                if moved_back:
                    record.signals.append(
                        f"burst_cooldown_reordered:{moved_back}")
            entry = candidates[idx]
            attempted.add(entry.id)
            if app.state.cfg.breaker_enforce:
                app.state.demotions.claim_probe(entry, time.time())
            payload = upstream_body(body, entry, est_tokens, stream=True)
            budget.calls += 1
            app.state.spreader.acquire(entry.id)
            inflight_held.append(entry.id)
            url = f"{entry.effective_base_url}/chat/completions"
            hdrs = {"Content-Type": "application/json"}
            key = app.state.provider_keys.get(entry.provider)
            if key:
                hdrs["Authorization"] = f"Bearer {key}"
            t_u0 = time.perf_counter()
            # Hoisted before the try (v0.7.0): the transport-error
            # handler below must know whether visible output was
            # already committed for THIS candidate — including when the
            # failure happened before the in-stream reset further down.
            committed = False
            # v0.12.0 (issue #35): True while the FIRST stream line is
            # still outstanding — the handler below reads it to tell a
            # TTFT hang (no first token within the cutoff) apart from
            # a mid-stream transport failure. Hoisted for the same
            # reason as committed.
            ttft_pending = False
            # v0.13.0 (issue #35 follow-up): True once the in-loop
            # slow-response check has judged this attempt a dribble —
            # the handler below reads it to tell a slow abort (first
            # token arrived, then a crawl) apart from a hang and from
            # a mid-stream transport failure. Hoisted with the stats
            # the attempt row carries, for the same reason.
            slow_pending = False
            slow_elapsed_ms = 0.0
            slow_tokens = 0
            try:
                # v0.12.0 (issue #35): the TTFT bound covers the wait
                # for response HEADERS too, not just the body reads
                # after them — a truly wedged upstream sends nothing
                # at all, and an unbounded stream entry held the turn
                # for the transport's flat 120 s in the scratch
                # acceptance run. ttft_pending is True across the
                # entry wait so the abort handler classifies an entry
                # timeout as the hang it is; it clears when headers
                # arrive and re-arms for the first line below.
                first_bound = min(cfg.stream_first_chunk_timeout_s,
                                  cfg.ttft_cutoff_s)
                ttft_pending = True
                stream_cm = http.stream("POST", url, json=payload,
                                        headers=hdrs)
                try:
                    resp = await asyncio.wait_for(
                        stream_cm.__aenter__(), timeout=first_bound)
                except BaseException:
                    try:
                        await stream_cm.__aexit__(None, None, None)
                    except Exception:  # noqa: BLE001 - best-effort close
                        pass
                    raise
                ttft_pending = False
                try:
                    if resp.status_code != 200:
                        # v0.10.11: free the in-flight slot first so the
                        # 429 is judged against the OTHER open calls.
                        _release_held()
                        raw = await asyncio.wait_for(
                            resp.aread(),
                            timeout=cfg.stream_first_chunk_timeout_s)
                        skipped.append({"model": entry.id,
                                        "reason": f"upstream_{resp.status_code}"})
                        _record_attempt(
                            app, record, client, entry,
                            outcome="failed", status=resp.status_code,
                            body_text=raw.decode("utf-8", "replace"),
                            headers=resp.headers)
                        # v0.11.0 scope breaker (mirrors JSON path).
                        _burn_key = _scope_burn_key(classify_failure(
                            entry=entry, status=resp.status_code,
                            body_text=raw.decode("utf-8", "replace"),
                            headers=resp.headers))
                        if _burn_key:
                            burned.add(_burn_key)
                        if entry.lane in FREE_LANES:
                            free_failures += 1
                        if resp.status_code in DEAD_LANE_STATUSES:
                            note_lane_dead(app, entry,
                                           f"upstream_{resp.status_code}")
                        idx = _next_idx(idx)
                        continue
                    app.state.spreader.note_ok(
                        entry.id, app.state.spreader.inflight.get(entry.id, 0))
                    assembler = ToolCallAssembler()
                    buffered: list[str] = []
                    decided: Optional[str] = None   # None | "text" | "tool"
                    committed = False
                    content_chars = 0
                    # v0.13.0: generation-progress accounting for the
                    # slow-response check — progress-bearing chars
                    # (text content, tool-call name/arguments,
                    # reasoning) and when the first of them arrived.
                    progress_chars = 0
                    first_progress_at: Optional[float] = None
                    saw_content = False
                    usage_data: dict[str, Any] = {}
                    retry_candidate = False
                    # v0.8.2 (F-11): the iteration is driven manually so
                    # each read carries its own bound — the first line
                    # gets the first-chunk bound, every later line the
                    # inter-chunk stall bound — instead of the client-
                    # wide flat 120 s read timeout, under which a
                    # wedged stream hung ~2 minutes before aborting.
                    # A bound expiry raises TimeoutError into the same
                    # handler as a transport drop, so the ADD-06 commit
                    # guard and pre-commit failover apply unchanged.
                    line_iter = resp.aiter_lines().__aiter__()
                    first_line = True
                    # v0.10.9 (ROUTER-STRESS-20261128): chunks before
                    # the first content/tool chunk (role-only deltas,
                    # keep-alives) are held, not committed, and an
                    # in-stream error event before any content is a
                    # FAILED ATTEMPT that fails over. Live: Groq's
                    # tool_use_failed arrives as a data: {"error":...}
                    # event after a role chunk; the role chunk used to
                    # commit the stream, so the error was handed to
                    # OpenClaw ("LLM request rejected: Tool call
                    # validation failed") instead of the next model.
                    pre_content: list[str] = []
                    stream_error: Optional[str] = None
                    ttft_pending = True
                    while True:
                        # v0.12.0 (issue #35): the TTFT cutoff governs
                        # the pre-first-line bound — the effective
                        # bound is the tighter of it and the v0.8.2
                        # first-chunk bound; the inter-chunk stall
                        # bound is unchanged.
                        bound = first_bound \
                            if first_line else cfg.stream_stall_timeout_s
                        try:
                            line = await asyncio.wait_for(
                                line_iter.__anext__(), timeout=bound)
                        except StopAsyncIteration:
                            break
                        first_line = False
                        ttft_pending = False
                        if not line.startswith("data:"):
                            continue
                        payload_str = line[5:].strip()
                        if payload_str == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(payload_str)
                        except ValueError:
                            continue
                        if isinstance(chunk.get("usage"), dict):
                            usage_data = chunk["usage"]
                        if isinstance(chunk.get("usageMetadata"), dict):
                            # Gemini-native stream shape: usage rides
                            # at chunk level, not inside a usage object.
                            usage_data = {**usage_data,
                                          "usageMetadata": chunk["usageMetadata"]}
                        if chunk.get("error") and not committed \
                                and decided != "tool":
                            stream_error = payload_str[:2000]
                            break
                        choice = (chunk.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        is_tool = bool(delta.get("tool_calls"))
                        is_text = isinstance(delta.get("content"), str) and delta["content"] != ""
                        # v0.13.0 (issue #35 follow-up): generation
                        # progress accounting + the slow-response
                        # check. Runs for EVERY data chunk, before the
                        # tool path's buffering continue, so neither
                        # path can dribble past it. Progress = chars
                        # the model actually generated (content,
                        # tool-call name/arguments, reasoning); the
                        # rate is estimated tokens (chars/4, the
                        # finalize path's own estimate) per second
                        # since the first progress-bearing chunk.
                        _progress = 0
                        if isinstance(delta.get("content"), str):
                            _progress += len(delta["content"])
                        for _tc in delta.get("tool_calls") or []:
                            _fn = (_tc or {}).get("function") or {}
                            if isinstance(_fn.get("name"), str):
                                _progress += len(_fn["name"])
                            if isinstance(_fn.get("arguments"), str):
                                _progress += len(_fn["arguments"])
                        for _rk in ("reasoning_content", "reasoning"):
                            if isinstance(delta.get(_rk), str):
                                _progress += len(delta[_rk])
                        if _progress:
                            progress_chars += _progress
                            if first_progress_at is None:
                                first_progress_at = time.perf_counter()
                        if first_progress_at is not None:
                            _now_pc = time.perf_counter()
                            _attempt_elapsed = _now_pc - t_u0
                            if _attempt_elapsed \
                                    > cfg.slow_response_budget_s:
                                _gen_elapsed = max(
                                    0.001, _now_pc - first_progress_at)
                                _est_tokens = progress_chars // 4
                                if _est_tokens / _gen_elapsed \
                                        < cfg.slow_response_min_rate_tps:
                                    slow_pending = True
                                    slow_elapsed_ms = \
                                        _attempt_elapsed * 1000
                                    slow_tokens = _est_tokens
                                    raise TimeoutError(
                                        "slow_response_cutoff")
                        sse_line = f"data: {payload_str}\n\n"
                        # v0.15.3: feed every chunk so finish_reason is
                        # captured on the text path too, not only tool.
                        assembler.feed(chunk)
                        if decided is None and is_tool:
                            decided = "tool"
                        elif decided is None and is_text:
                            decided = "text"
                        if decided == "tool":
                            # Buffer tool-call chunks to completion; the
                            # client sees nothing until validation passes.
                            if pre_content:
                                buffered.extend(pre_content)
                                pre_content = []
                            buffered.append(sse_line)
                            continue
                        # text path: commit at first content chunk
                        if is_text:
                            saw_content = True
                            content_chars += len(delta["content"])
                        if not committed and not is_text:
                            pre_content.append(sse_line)
                            continue
                        if pre_content:
                            for held in pre_content:
                                yield held
                            pre_content = []
                        committed = True
                        yield sse_line
                    record.latency_upstream_ms += (time.perf_counter() - t_u0) * 1000
                    if stream_error is not None:
                        skipped.append({"model": entry.id,
                                        "reason": "upstream_stream_error"})
                        record.signals.append(
                            f"stream_error_before_commit:{entry.id}")
                        _record_attempt(app, record, client, entry,
                                        outcome="failed", status=None,
                                        body_text=stream_error)
                        # In-stream errors carry no status to classify
                        # a scope from: counts toward the bound, burns
                        # nothing (v0.11.0).
                        if entry.lane in FREE_LANES:
                            free_failures += 1
                        idx = _next_idx(idx)
                        continue
                    for held in pre_content:
                        yield held

                    if decided == "tool":
                        assembled = assembler.assembled_response()
                        # v0.8.2: budget-truncated mid-tool-call (F-09
                        # ledger gap) — classified on the attempt row.
                        truncated_tc = assembler.finish_reason == "length" \
                            and assembler.has_tool_calls
                        failures = validate_response(
                            assembled, tools=tools or None, json_mode=False)
                        if failures and not escalated:
                            entry_q = _selection_quality(
                                entry, task_class, bool(tools))
                            target_q = entry_q + 1
                            esc_idx = next(
                                (j for j in range(idx + 1, len(candidates))
                                 if _selection_quality(candidates[j], task_class,
                                                       bool(tools)) >= target_q),
                                None)
                            if esc_idx is None:
                                # Same fallback as the JSON path: next
                                # candidate at >= current quality beats
                                # serving a known-invalid tool call.
                                esc_idx = next(
                                    (j for j in range(idx + 1, len(candidates))
                                     if _selection_quality(candidates[j],
                                                           task_class,
                                                           bool(tools))
                                     >= entry_q),
                                    None)
                            if esc_idx is None and failures:
                                record.signals.append(
                                    "validation_failed_no_escalation:"
                                    + ",".join(failures))
                            if esc_idx is not None:
                                escalated = True
                                record.escalation_reasons = failures
                                skipped.append({
                                    "model": entry.id,
                                    "reason": "validation_failed:" + ",".join(failures)})
                                idx = esc_idx
                                retry_candidate = True
                        if retry_candidate:
                            _r_in, _r_out, _ = _usage_counts(
                                usage_data, est_tokens)
                            _record_attempt(
                                app, record, client, entry,
                                outcome="served",
                                units=_r_in + _r_out,
                                truncated_tool_call=truncated_tc,
                                length_no_content=(
                                    "length_no_content" in failures),
                                usage=usage_data)
                            continue
                        for sse_line in buffered:
                            yield sse_line
                        yield "data: [DONE]\n\n"
                        # v0.8.3: the streaming path prices cached
                        # tokens too — before, it never passed them
                        # and the finalize hard-coded cached_tokens=0.
                        in_tok, out_tok, cached = _usage_counts(
                            usage_data, est_tokens)
                        cost = entry.estimate_cost(in_tok, out_tok, cached)
                        _finalize_stream(app, record, entry, client, conv_key,
                                         level, task_class, in_tok, out_tok, cost,
                                         _escalated_for(entry),
                                         truncated_tool_call=truncated_tc,
                                         cached_tokens=cached,
                                         usage=usage_data,
                                         finish_reason=assembler.finish_reason,
                                         has_tools=True,
                                         length_no_content=(
                                             "length_no_content" in failures))
                        finalized = True
                        return
                    # text path finished (already committed live)
                    log_failures = validate_streamed_text_outcome(
                        saw_content=saw_content,
                        finish_reason=assembler.finish_reason,
                        content_chars=content_chars)
                    if log_failures:
                        record.signals.append(
                            "stream_text_log_only:" + ",".join(log_failures))
                    yield "data: [DONE]\n\n"
                    in_tok, out_tok, cached = _usage_counts(
                        usage_data, est_tokens)
                    if not out_tok:
                        out_tok = max(1, content_chars // 4)
                    cost = entry.estimate_cost(in_tok, out_tok, cached)
                    _finalize_stream(app, record, entry, client, conv_key,
                                     level, task_class, in_tok, out_tok, cost,
                                     _escalated_for(entry),
                                     cached_tokens=cached,
                                     usage=usage_data,
                                     finish_reason=assembler.finish_reason,
                                     has_tools=bool(tools),
                                     length_no_content=(
                                         "length_no_content" in log_failures))
                    finalized = True
                    return
                finally:
                    await stream_cm.__aexit__(None, None, None)
            except (httpx.TimeoutException, httpx.TransportError,
                    TimeoutError) as exc:
                elapsed_ms = (time.perf_counter() - t_u0) * 1000
                record.latency_upstream_ms += elapsed_ms
                # v0.12.0 (issue #35): a bare TimeoutError while the
                # FIRST line is still outstanding is a hang — the TTFT
                # cutoff (or the v0.8.2 first-chunk bound; the same
                # silence) fired before any token arrived. It gets its
                # own failure class instead of the generic transport
                # class, so the ledger can tell a wedged model from a
                # dropped connection. A hang is never committed (no
                # line was ever received), so the commit guard below
                # is unreachable for it and pre-commit failover applies.
                is_hang = isinstance(exc, TimeoutError) \
                    and not isinstance(exc, httpx.TimeoutException) \
                    and ttft_pending
                # v0.13.0 (issue #35 follow-up): a bare TimeoutError
                # the in-loop slow-response check raised itself
                # (slow_pending set) is a dribble — the first token
                # arrived, then generation crawled below the rate
                # floor past the budget. Its own failure class, like
                # the hang; unlike a hang it MAY be committed (the
                # text path commits at first content), so the commit
                # guard below decides failover vs typed termination
                # exactly as it does for a transport drop.
                is_slow = isinstance(exc, TimeoutError) \
                    and not isinstance(exc, httpx.TimeoutException) \
                    and slow_pending
                # v0.8.0: the attempt is recorded FIRST in this handler —
                # when the v0.7.0 commit guard merges in, its post-commit
                # return path must not bypass the ledger write.
                if is_hang:
                    _record_attempt(app, record, client, entry,
                                    outcome="failed", hang=True,
                                    hang_elapsed_ms=elapsed_ms)
                    record.signals.append(f"upstream_hang:{entry.id}")
                elif is_slow:
                    _record_attempt(app, record, client, entry,
                                    outcome="failed", slow=True,
                                    slow_elapsed_ms=slow_elapsed_ms,
                                    slow_tokens=slow_tokens)
                    record.signals.append(f"upstream_slow:{entry.id}")
                else:
                    _record_attempt(app, record, client, entry,
                                    outcome="failed", transport=True)
                # v0.8.2 (F-11): EVERY streaming abort — transport drop
                # or one of the new first-chunk / stall bounds firing
                # (a bare TimeoutError, not httpx's) — cools the entry,
                # committed or not, so the client's retry lands on a
                # sibling instead of re-picking the stalling entry.
                note_stream_abort(app, entry)
                if isinstance(exc, TimeoutError) and not isinstance(
                        exc, httpx.TimeoutException):
                    record.signals.append(
                        f"stream_bound_timeout:{entry.id}")
                if committed:
                    # Commit guard (ADD-06, v0.7.0): visible output from
                    # this model is already with the client. Failing
                    # over would append a SECOND model's output to the
                    # same stream — a corrupt transcript the client
                    # cannot separate. Terminate the stream with a
                    # typed error event instead; the route row carries
                    # the signal for the failure log. (The tool path
                    # never reaches this branch: its chunks are buffered
                    # until validation, so committed stays False and
                    # pre-commit failover below still applies.)
                    skipped.append({"model": entry.id,
                                    "reason": "stream_failed_after_commit"})
                    record.signals.append(
                        f"stream_aborted_after_commit:{entry.id}")
                    record.model = entry.id
                    record.lane = entry.lane
                    record.status = 502
                    record.upstream_failure = True
                    record.latency_upstream_ms = round(
                        record.latency_upstream_ms, 2)
                    telemetry.write(record)
                    yield ("data: " + json.dumps({
                        "error": {
                            "message": "upstream stream interrupted after partial output",
                            "type": "upstream_error",
                            "code": "stream_interrupted"}}) + "\n\n")
                    finalized = True
                    return
                skipped.append({"model": entry.id,
                                "reason": "upstream_hang" if is_hang
                                else "upstream_slow" if is_slow
                                else "upstream_unreachable"})
                if entry.lane in FREE_LANES:
                    free_failures += 1
                idx = _next_idx(idx)
                continue
        if not finalized:
            record.status = 429
            record.upstream_failure = True
            if spillway_reason is not None:
                # The spillway was attempted and its candidates failed
                # upstream too — the row still records the escalation.
                record.escalated = True
            if stepup_reason is not None:
                record.escalated = True
                if STEPUP_REASON not in record.escalation_reasons:
                    record.escalation_reasons = [
                        *record.escalation_reasons, STEPUP_REASON]
            telemetry.write(record)
            yield ("data: " + json.dumps({
                "error": {"message": "all candidate models are rate-limited or failing",
                          "type": "rate_limited", "code": "rate_limited"}}) + "\n\n")

    return StreamingResponse(produce(), media_type="text/event-stream",
                             headers=headers)


def _finalize_stream(app: FastAPI, record: RouteRecord, entry: ModelEntry,
                     client: ClientPolicy, conv_key: str, level: int,
                     task_class: str, in_tok: int, out_tok: int, cost: float,
                     escalated: bool,
                     truncated_tool_call: bool = False,
                     cached_tokens: int = 0,
                     usage: Any = None,
                     finish_reason: Optional[str] = None,
                     has_tools: bool = False,
                     length_no_content: bool = False) -> None:
    record.model = entry.id
    record.lane = entry.lane
    record.escalated = escalated
    record.input_tokens, record.output_tokens = in_tok, out_tok
    record.cached_tokens = cached_tokens
    record.cost_usd = cost
    record.status = 200
    record.latency_upstream_ms = round(record.latency_upstream_ms, 2)
    app.state.store.record_usage(UsageEvent(
        ts=time.time(), client_id=client.id, provider=entry.provider,
        model_id=entry.id, lane=entry.lane, level=level, task_class=task_class,
        input_tokens=in_tok, output_tokens=out_tok,
        cached_tokens=cached_tokens,
        cost_usd=cost, estimated=False, data_class=record.data_class))
    _record_attempt(app, record, client, entry,
                    outcome="served", units=in_tok + out_tok,
                    truncated_tool_call=truncated_tool_call,
                    length_no_content=length_no_content,
                    length_finish=has_tools and not truncated_tool_call
                    and finish_reason == "length",
                    usage=usage)
    note_sensitive_paid_serve(app, record, client, entry, cost)
    record.finish_reason = finish_reason
    if finish_reason == "length":
        app.state.sticky.invalidate(conv_key)
        record.signals.append(f"sticky_broken_length_finish:{entry.id}")
    else:
        app.state.sticky.set(conv_key, entry.id, level)
    app.state.telemetry.write(record)


# Local/dev entry point:  uvicorn gateway:app
app = create_app() if os.environ.get("SOVEREIGN_DEV_SERVE") == "1" else None  # type: ignore
