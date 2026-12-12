"""Check a private registry candidate using provider-free shadow requests."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from gateway import GatewayConfig, create_app
from pools import pool_for
from registry import load_registry


FLINT = "openrouter/flint-latest-free"


def forbidden(_request):
    raise AssertionError("Shadow validation attempted provider inference")


async def check(entry, clock):
    with TemporaryDirectory(prefix="flint-shadow-") as directory:
        state = Path(directory)
        path = state / "registry.json"
        path.write_text(json.dumps({"models": [entry]}), encoding="utf-8")
        clients = [
            {"id": name, "key_sha256": hashlib.sha256(name.encode()).hexdigest(),
             "default_data_class": name, "lanes": ["public-only-free"]}
            for name in ("public", "internal", "sensitive")
        ]
        (state / "clients.json").write_text(json.dumps({"clients": clients}))
        cfg = GatewayConfig(state_dir=state, registry_path=path, sidecar_url=None,
                            provider_keys={"openrouter": "synthetic-provider-key"},
                            emergency_enabled=False, registry_watch_seconds=0)
        with patch.dict(os.environ, {"OPERATOR_POLICY_DB": str(state / "unused.sqlite")}, clear=True):
            with patch("time.time", return_value=clock):
                app = create_app(cfg, upstream_transport=httpx.MockTransport(forbidden))
                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app), base_url="http://shadow.invalid"
                    ) as local:
                        async def shadow(client, model="auto"):
                            reply = await local.post(
                                "/v1/shadow", headers={"Authorization": f"Bearer {client}"},
                                json={"model": model, "messages": [{"role": "user", "content": "Hello"}]},
                            )
                            assert reply.status_code == 200
                            return reply.json()

                        def skipped(result, reason):
                            return {"model": FLINT, "reason": reason} in result["skipped"]

                        allowed = await shadow("public")
                        assert allowed["would_route_to"]["model"] == FLINT
                        for name, reason in (("internal", "public_data_only"),
                                             ("sensitive", "sensitive_spillway_excluded")):
                            automatic = await shadow(name)
                            assert automatic["would_route_to"] is None and skipped(automatic, reason)
                            pinned = await shadow(name, FLINT)
                            assert pinned["would_route_to"] is None
                            assert skipped(pinned, "pin_blocked:public_data_only")

                        quota = app.state.store
                        for windows, reason in (([(20, 0)], "rate_limited_rpm"),
                                                ([(0, 0), (1000, 0)], "rate_limited_rpd")):
                            with patch.object(quota, "window_usage", side_effect=windows) as usage:
                                result = await shadow("public")
                                assert result["would_route_to"] is None and skipped(result, reason)
                                assert all(call.args[0] == "openrouter" for call in usage.call_args_list)
                        with patch.object(quota, "window_usage", return_value=(20, 0)):
                            limited_pin = await shadow("public", FLINT)
                            assert limited_pin["would_route_to"]["model"] == FLINT
                            assert skipped(limited_pin, "rate_limited_rpm")

                        # A synthetic paid clone isolates the spillway flag from the
                        # real route's public-only gate. Prove both sides of the gate.
                        paid = {**entry, "lane": "paid", "public_data_only": False, "limits": {}}
                        for excluded in (True, False):
                            paid["spillway_sensitive_excluded"] = excluded
                            path.write_text(json.dumps({"models": [paid]}), encoding="utf-8")
                            result = await shadow("sensitive")
                            if excluded:
                                assert result["would_route_to"] is None
                                assert skipped(result, "sensitive_spillway_excluded")
                            else:
                                assert result["would_route_to"]["model"] == FLINT
                                assert {"model": "-", "reason": "paid_spillway_pass"} in result["skipped"]
                finally:
                    await app.state.http.aclose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    entry = load_registry(args.candidate).get(FLINT)
    assert entry and entry.enabled and entry.lane == "public-only-free"
    assert entry.public_data_only and not entry.sensitive_cleared and entry.spillway_sensitive_excluded
    assert entry.limits == {"rpd": 1000, "rpm": 20}
    assert entry.quota_pool_id == "openrouter-free" and pool_for(entry).id == "openrouter-free"
    raw = next(row for row in json.loads(args.candidate.read_bytes())["models"] if row["id"] == FLINT)
    clock = datetime(2026, 12, 11, 18, tzinfo=timezone.utc).timestamp()
    asyncio.run(check(raw, clock))
    print("PASS: Flint public routing, internal and sensitive rejection, and explicit pin safety")
    print("PASS: provider RPM/RPD thresholds and derived OpenRouter free-pool identity")
    print("PASS: sensitive spillway exclusion and synthetic negative control")


if __name__ == "__main__":
    main()
