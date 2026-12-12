"""Provider definitions shared by the console, key writer and model keeper.

Built-in providers are fixed here. Custom OpenAI-compatible providers (a name
and an https base URL) are stored in ``providers.json`` beside the key files,
written only by the key writer. Nothing here touches a key value. There is no
cap on how many custom providers exist.
"""
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

BUILTIN = (
    "aion", "anthropic", "cerebras", "cloudflare", "deepinfra", "deepseek",
    "google", "groq", "huggingface", "jina", "kilo", "meta", "mistral",
    "novita", "nrouter", "nvidia", "ollama", "openai", "openrouter",
    "orcarouter", "siliconflow", "unorouter", "voyage", "zai",
)

# Presets: providers with a known OpenAI-compatible base URL. The wizard lists
# these first; an existing registry route's own base_url wins over a preset.
PRESETS = {
    "aion": "https://api.aionlabs.ai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "deepinfra": "https://api.deepinfra.com/v1/openai",
    "deepseek": "https://api.deepseek.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "huggingface": "https://router.huggingface.co/v1",
    "kilo": "https://ai-gateway.kilo.ai/api/v1",
    "mistral": "https://api.mistral.ai/v1",
    "novita": "https://api.novita.ai/v1",
    "nrouter": "https://api.nrouter.ai/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "ollama": "https://ollama.com/v1",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "orcarouter": "https://api.orcarouter.ai/v1",
    "siliconflow": "https://api.siliconflow.com/v1",
    "unorouter": "https://api.unorouter.com/v1",
    "zai": "https://api.z.ai/v1",
}

NAME = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
MAX_FILE = 1_000_000
MAX_MODELS = 5000


def valid_name(name):
    return isinstance(name, str) and bool(NAME.match(name))


def check_base_url(url, resolve=True):
    """The normalised base URL, or None. https only, no credentials, no query,
    port 443, and the host must be a public address (not loopback, private,
    link-local or reserved). With resolve, every address it resolves to is checked."""
    if not isinstance(url, str) or not 12 <= len(url) <= 300 or not url.isascii() or not url.isprintable():
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if (parts.scheme != "https" or not host or parts.username or parts.password
            or parts.query or parts.fragment or port not in (None, 443) or " " in url):
        return None
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home")):
        return None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
        if "." not in host:
            return None
    if literal is not None and not public_address(literal):
        return None
    if resolve and literal is None:
        try:
            found = {item[4][0] for item in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
        except OSError:
            return None
        if not found or not all(public_address(ipaddress.ip_address(a)) for a in found):
            return None
    return f"https://{host}{parts.path.rstrip('/')}"


def public_address(address):
    return address.is_global and not address.is_multicast


def load_custom(directory):
    """{name: {"label", "base_url"}} from providers.json; empty if absent or bad."""
    try:
        raw = json.loads((directory / "providers.json").read_bytes()[:MAX_FILE])
        items = raw["providers"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(items, dict):
        return {}
    return {name: {"label": str(item.get("label") or name)[:60], "base_url": item["base_url"]}
            for name, item in items.items()
            if valid_name(name) and name not in BUILTIN and isinstance(item, dict)
            and check_base_url(item.get("base_url"), resolve=False) == item.get("base_url")}


def known(directory):
    return BUILTIN + tuple(sorted(load_custom(directory)))


def per_million(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number * 1_000_000, 6) if number >= 0 else None


def parse_models(payload):
    """Listings from an OpenAI-style /models body: id, price per million
    tokens (None when unlisted), context, reasoning flag, capabilities."""
    try:
        items = json.loads(payload)["data"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("unexpected model list")
    if not isinstance(items, list):
        raise ValueError("unexpected model list")
    found = {}
    for item in items[:MAX_MODELS]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"] or len(item["id"]) > 200:
            continue
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        top = item.get("top_provider") if isinstance(item.get("top_provider"), dict) else {}
        context = item.get("context_length") or top.get("context_length") or item.get("max_context_length") or item.get("context_window")
        architecture = item.get("architecture") if isinstance(item.get("architecture"), dict) else {}
        found[item["id"]] = {
            "id": item["id"],
            "input": per_million(pricing.get("prompt")),
            "output": per_million(pricing.get("completion")),
            "context": context if isinstance(context, int) and 0 < context < 100_000_000 else None,
            "reasoning": "reasoning" in (item.get("supported_parameters") or []),
            "modalities": architecture.get("output_modalities") or [],
            "capabilities": item.get("capabilities") if isinstance(item.get("capabilities"), dict) else {},
        }
    if not found:
        raise ValueError("no models listed")
    return [found[k] for k in sorted(found)]
