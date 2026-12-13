"""Eligibility shared by the OpenRouter catalog and disabled-route importer."""
from decimal import Decimal, InvalidOperation

CATALOG_ONLY_LABELS = {
    "batch_api": "Requires Batch API",
    "mixed_or_non_text_output": "Requires output-modality support",
    "dynamic_pricing": "No fixed token price",
    "pricing_unavailable": "Published token pricing unavailable",
    "existing_model_resolution": "Would change an existing model lookup",
}


def catalog_only_reason(slug: str, card: dict, existing_names: set[str]) -> str | None:
    if slug.endswith(":batch"):
        return "batch_api"
    architecture = card.get("architecture")
    if not isinstance(architecture, dict):
        return "mixed_or_non_text_output"
    inputs = architecture.get("input_modalities")
    if not isinstance(inputs, list) or "text" not in inputs or architecture.get("output_modalities") != ["text"]:
        return "mixed_or_non_text_output"
    pricing = card.get("pricing")
    try:
        prices = [Decimal(str(pricing[key])) for key in ("prompt", "completion")]
    except (KeyError, TypeError, InvalidOperation):
        return "pricing_unavailable"
    if any(rate.is_finite() and rate == -1 for rate in prices):
        return "dynamic_pricing"
    if any(not rate.is_finite() or not 0 <= rate <= 1 for rate in prices):
        return "pricing_unavailable"
    if slug in existing_names or f"openrouter/{slug}" in existing_names:
        return "existing_model_resolution"
    return None
