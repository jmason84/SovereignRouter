"""Prepare a registry candidate from two read-only snapshots, without deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from registry import load_registry


KEEPER_ONLY = frozenset({
    "nvidia/ising-calibration-1.5-31b",
    "kilo/nemotron-3.5-lightning-free",
    "nvidia/laguna-xs-2.1",
    "nvidia/nemotron-3.5-bolt-e4b",
    "openrouter/solar-mini-4-5",
    "deepinfra/mistral-nemo-instruct-2407",
    "openrouter/ling-3.0-flash",
    "siliconflow/qwen2.5-7b-instruct",
    "openrouter/glm-flash-latest",
    "nvidia/inkling-2-mini",
    "kilo/nemotron-3-nano-omni-30b-a3b-reasoning-free",
})


def load_snapshot(path):
    raw = path.read_bytes()
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
        raise ValueError(f"{path}: expected a registry object with a models array")
    load_registry(path)
    if path.read_bytes() != raw:
        raise ValueError(f"{path}: registry changed while reading. Capture a stable snapshot.")
    return payload, hashlib.sha256(raw).hexdigest()


def compare(gateway, keeper):
    gateway_rows = {row["id"]: row for row in gateway["models"]}
    keeper_rows = {row["id"]: row for row in keeper["models"]}
    fields = {}
    missing = object()
    for name in sorted(gateway_rows.keys() & keeper_rows.keys()):
        current, alternate = gateway_rows[name], keeper_rows[name]
        changed = sorted(k for k in current.keys() | alternate.keys()
                         if current.get(k, missing) != alternate.get(k, missing))
        if changed:
            fields[name] = changed
    root_keys = (gateway.keys() | keeper.keys()) - {"models"}
    return {
        "gateway_only": sorted(gateway_rows.keys() - keeper_rows.keys()),
        "keeper_only": sorted(keeper_rows.keys() - gateway_rows.keys()),
        "shared_entry_changed_fields": fields,
        "root_changed_fields": sorted(k for k in root_keys
                                      if gateway.get(k, missing) != keeper.get(k, missing)),
    }


def assemble(gateway, keeper, report, *, keep_gateway_on_conflict=False):
    extra = set(report["keeper_only"])
    if extra != KEEPER_ONLY:
        raise ValueError(f"Keeper-only set differs from the verified eleven: "
                         f"missing={sorted(KEEPER_ONLY - extra)}, unexpected={sorted(extra - KEEPER_ONLY)}")
    if not keep_gateway_on_conflict and (
        report["shared_entry_changed_fields"] or report["root_changed_fields"]
    ):
        raise ValueError("Review the conflicts before opting to keep gateway values for shared fields")
    return {
        **gateway,
        "models": gateway["models"] + [row for row in keeper["models"] if row["id"] in extra],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gateway_snapshot", type=Path)
    parser.add_argument("keeper_snapshot", type=Path)
    parser.add_argument("--candidate", type=Path, help="new local draft output file")
    parser.add_argument("--keep-gateway-on-conflict", action="store_true",
                        help="after review, keep gateway values for shared routes and root metadata")
    args = parser.parse_args()
    try:
        gateway, gateway_sha = load_snapshot(args.gateway_snapshot)
        keeper, keeper_sha = load_snapshot(args.keeper_snapshot)
        report = compare(gateway, keeper)
        print(json.dumps({"gateway_sha256": gateway_sha, "keeper_sha256": keeper_sha,
                          **report}, indent=2))
        if args.candidate:
            draft = assemble(gateway, keeper, report,
                             keep_gateway_on_conflict=args.keep_gateway_on_conflict)
            with tempfile.NamedTemporaryFile(mode="w+", encoding="utf-8") as validation:
                json.dump(draft, validation, indent=2, ensure_ascii=False)
                validation.write("\n")
                validation.flush()
                load_registry(validation.name)
                validation.seek(0)
                with args.candidate.open("x", encoding="utf-8") as output:
                    output.write(validation.read())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Registry preparation stopped: {exc}\n")


if __name__ == "__main__":
    main()
