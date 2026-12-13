"""Run the repository's golden verifier against a local ASGI gateway."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
from unittest.mock import patch

import httpx


async def run(repo: Path, now: float, *, local_sidecar: bool = False) -> dict:
    sys.path[:0] = [str(repo / "src"), str(repo / "tools")]
    import gateway
    import golden_replay as replay
    from registry import load_registry

    sidecar_transport = None
    if local_sidecar:
        sys.path.insert(0, str(repo / "classifier"))
        import sidecar

        sidecar_transport = httpx.ASGITransport(app=sidecar.app)

    registry_file = repo / "src/registry.json"
    clients_file = repo / "src/clients.example.json"
    golden_file = repo / "tests/golden/golden_set.json"
    baseline_file = repo / "tests/golden/capture-2026-11-15-v091.json"

    golden = json.loads(golden_file.read_text())
    items = golden["items"]
    clients = json.loads(clients_file.read_text())
    clients.pop("admin_key_sha256", None)
    keys = {row["id"]: f"synthetic-golden-{row['id']}" for row in clients["clients"]}
    for row in clients["clients"]:
        row["key_sha256"] = hashlib.sha256(keys[row["id"]].encode()).hexdigest()
    registry = load_registry(registry_file)
    provider_keys = {row.provider: "synthetic-golden-provider" for row in registry.entries}
    network_attempts = Counter()

    def reject_upstream(request: httpx.Request) -> httpx.Response:
        network_attempts["upstream"] += 1
        raise AssertionError("Golden shadow attempted provider inference")

    def reject_socket(*args, **kwargs):
        network_attempts["socket"] += 1
        raise AssertionError("Golden shadow attempted a socket connection")

    with tempfile.TemporaryDirectory(prefix="sovereign-golden-") as temp:
        state = Path(temp)
        (state / "clients.json").write_text(json.dumps(clients))
        # A missing isolated policy DB represents revision 0.
        with (
            patch.dict(os.environ, {"OPERATOR_POLICY_DB": str(state / "policy.sqlite")}),
            patch("time.time", return_value=now),
            patch.object(socket.socket, "connect", reject_socket),
            patch.object(socket.socket, "connect_ex", reject_socket),
        ):
            config = gateway.GatewayConfig(
                state_dir=state,
                registry_path=registry_file,
                sidecar_url="http://local-sidecar.invalid" if local_sidecar else None,
                provider_keys=provider_keys,
            )
            app = gateway.create_app(
                config,
                upstream_transport=httpx.MockTransport(reject_upstream),
                sidecar_transport=sidecar_transport,
            )
            outcomes = {}
            violations = {}
            status = Counter()
            public_sensitive = []
            classifier_layers = Counter()
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://golden.invalid"
                ) as local:
                    for item in items:
                        body = item["body"]
                        if item.get("pad_to_tokens"):
                            body = replay.pad_body(body, int(item["pad_to_tokens"]))
                        response = await local.post(
                            "/v1/shadow", json=body,
                            headers={"Authorization": f"Bearer {keys[item['client']]}"},
                        )
                        status[response.status_code] += 1
                        shadow = response.json() if response.is_success else {"error": f"http_{response.status_code}"}
                        outcomes[item["id"]] = (
                            {"error": shadow["error"]} if shadow.get("error") else replay.outcome_of(shadow)
                        )
                        classifier = shadow.get("classifier") or {}
                        classifier_layers[classifier.get("layer", "unknown")] += 1
                        issues = replay.verify(item, shadow)
                        if issues:
                            violations[item["id"]] = issues
                        route = shadow.get("would_route_to") or {}
                        if shadow.get("data_class") == "sensitive" and route.get("lane") == "public-only-free":
                            public_sensitive.append(item["id"])
            finally:
                await app.state.http.aclose()
                if sidecar_transport is not None:
                    await app.state.classifier._client.aclose()
            assert not network_attempts, network_attempts
            assert not public_sensitive, public_sensitive
    historical = json.loads(baseline_file.read_text())["items"]
    drift = replay.diff_outcomes(historical, outcomes)
    new, known = replay.tally(violations, items)
    return {
        **({"classifier_layers": dict(classifier_layers)} if local_sidecar else {}),
        "fixture_sha256": hashlib.sha256(golden_file.read_bytes()).hexdigest(),
        "registry_sha256": hashlib.sha256(registry_file.read_bytes()).hexdigest(),
        "client_template_sha256": hashlib.sha256(clients_file.read_bytes()).hexdigest(),
        "clock_utc": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "gateway_version": gateway.VERSION,
        "items": len(items),
        "registry_entries": len(registry.entries),
        "status": dict(status),
        "served_shadow_decisions": sum(bool(x.get("would_route_to")) for x in outcomes.values()),
        "new_verifier_messages": sum(map(len, new.values())),
        "known_verifier_messages": sum(map(len, known.values())),
        "new_failed_items": len(new),
        "known_failed_items": len(known),
        "new_messages_by_type": dict(Counter(issue.split(":", 1)[0] for issues in new.values() for issue in issues)),
        "historical_capture": baseline_file.name,
        "historical_drift_items": len(drift),
        "historical_drift_fields": dict(Counter(field for diff in drift for field in diff.get("fields", []))),
        "network_attempts": dict(network_attempts),
        "sensitive_to_public_first_choice": public_sensitive,
        "new_findings": new,
        "known_findings": known,
        "outcomes": outcomes,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--local-sidecar", action="store_true",
                        help="use the bundled TF-IDF classifier in-process")
    parser.add_argument("--strict", action="store_true",
                        help="fail if any fixture, including annotated fixtures, fails")
    args = parser.parse_args()
    fixed = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc).timestamp()
    # Do not inherit provider keys or gateway overrides from the operator shell.
    # Exercise the local heuristic so optional tokenizer assets are never loaded.
    os.environ.clear()
    os.environ["TZ"] = "UTC"
    time.tzset()
    os.environ["CLASSIFIER_EMBEDDER"] = "tfidf"
    os.environ["ARCH_ROUTER_ENABLED"] = "0"
    sys.modules["tiktoken"] = None
    result = asyncio.run(run(args.repo.resolve(), fixed, local_sidecar=args.local_sidecar))
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: value for key, value in result.items()
                      if key not in {"outcomes", "new_findings", "known_findings"}}, indent=2))


    failed = (result["new_failed_items"] or result["known_failed_items"]
              or result["served_shadow_decisions"] != result["items"])
    return int(args.strict and bool(failed))


if __name__ == "__main__":
    sys.exit(main())
