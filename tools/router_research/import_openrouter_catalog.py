#!/usr/bin/env python3
"""Merge a public OpenRouter snapshot into a disabled-only registry candidate."""

from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src") if "__file__" in globals()
                and __file__ != "<stdin>" else "/app")
from registry import load_registry

URL = "https://openrouter.ai/api/v1/models"
MAX_BYTES = 8 * 1024 * 1024
SLUG = re.compile(r"~?[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_catalog(path: Path | None) -> dict:
    if path:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    else:
        request = Request(URL, headers={"Accept": "application/json"})
        with build_opener(NoRedirect).open(request, timeout=12) as response:
            raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("OpenRouter catalog exceeds the size limit")
    payload = json.loads(raw)
    rows = payload.get("data")
    if not isinstance(rows, list) or not rows:
        raise ValueError("OpenRouter catalog has no model list")
    ids = [row.get("id") for row in rows]
    if any(not isinstance(slug, str) or not SLUG.fullmatch(slug) for slug in ids):
        raise ValueError("Unexpected model slug")
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate OpenRouter model slugs")
    return dict(zip(ids, rows))


def price(value: str) -> float:
    units = Decimal(value)
    if not units.is_finite() or units < 0 or units > 1:
        raise ValueError("Unexpected OpenRouter per-token price")
    return float(units * 1_000_000)


def resolution(registry, names: set[str]) -> dict[str, str | None]:
    return {name: entry.id if (entry := registry.get(name)) else None for name in names}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--catalog", type=Path, help="use a saved public catalog snapshot")
    parser.add_argument("--date", required=True, help="catalog capture date (YYYY-MM-DD)")
    args = parser.parse_args()
    document = json.loads(args.registry.read_bytes())
    existing = load_registry(args.registry)
    catalog = read_catalog(args.catalog)
    ids = {row.id for row in existing.entries}
    upstream = {row.model for row in existing.entries}
    configured = {row.model for row in existing.entries if row.provider == "openrouter"}
    names = ids | upstream
    checks = resolution(existing, names)
    stats = Counter()
    skipped = {}
    for slug, card in sorted(catalog.items()):
        if slug in configured:
            stats["already_registered"] += 1
            continue
        architecture = card.get("architecture") or {}
        route_id = f"openrouter/{slug}"
        pricing = card["pricing"]
        reason = None
        if slug.endswith(":batch"):
            reason = "batch_api"
        elif ("text" not in architecture.get("input_modalities", [])
              or architecture.get("output_modalities") != ["text"]):
            reason = "mixed_or_non_text_output"
        elif any(Decimal(pricing[key]) == -1 for key in ("prompt", "completion")):
            reason = "dynamic_pricing"
        elif slug in names or route_id in names:
            reason = "existing_model_resolution"
        if reason:
            skipped[slug] = reason
            stats[reason] += 1
            continue

        context = card["context_length"]
        if type(context) is not int or context <= 0:
            raise ValueError(f"Missing positive context for {slug}")
        parameters = card.get("supported_parameters") or []
        input_rate = price(pricing["prompt"])
        output_rate = price(pricing["completion"])
        is_free = slug.endswith(":free") and input_rate == output_rate == 0
        row = {
            "id": route_id, "provider": "openrouter", "model": slug,
            "lane": "public-only-free" if is_free else "paid", "enabled": False,
            "public_data_only": True, "sensitive_cleared": False, "spillway_sensitive_excluded": True,
            "quality": {"chat": 1}, "context_tokens": context,
            "supports_tools": "tools" in parameters,
            "supports_vision": "image" in architecture["input_modalities"],
            "reasoning": "reasoning" in parameters,
            "input_usd_per_million": input_rate, "output_usd_per_million": output_rate,
            "price_source": URL, "price_confidence": "verified", "price_verified_at": args.date,
            "quota_pool_id": "openrouter-free" if is_free else "openrouter-paid",
            "notes": "Catalog import. Quality score is a schema placeholder. Inference and data terms "
                     "are untested. Prices are published base token rates; provider or modality fees may vary.",
        }
        if "input_cache_read" in pricing:
            row["cached_input_usd_per_million"] = price(pricing["input_cache_read"])
        document["models"].append(row)
        stats["added_disabled"] += 1

    output = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    with TemporaryDirectory() as temp:
        path = Path(temp) / "candidate.json"
        path.write_text(output, encoding="utf-8")
        candidate = load_registry(path)
    if resolution(candidate, names) != checks:
        raise ValueError("Candidate changes existing model-name resolution")
    if [r.id for r in existing.entries if r.enabled] != [r.id for r in candidate.entries if r.enabled]:
        raise ValueError("Candidate changes the enabled route list")
    summary = {"public_models": len(catalog), "registry_before": len(existing.entries),
               "registry_after": len(candidate.entries),
               "enabled": sum(row.enabled for row in candidate.entries),
               "counts": dict(sorted(stats.items())),
               "resolution_conflicts": sorted(slug for slug, reason in skipped.items()
                                              if reason == "existing_model_resolution")}
    print(json.dumps(summary), file=sys.stderr)
    sys.stdout.write(output)


if __name__ == "__main__":
    main()
