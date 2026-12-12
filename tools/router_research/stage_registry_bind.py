"""Exercise registry parity with temporary Linux bind mounts and ASGI only.

Run from the repo root:
    unshare -Urnm python tools/router_research/stage_registry_bind.py
"""
import argparse
import asyncio
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx


class EnabledRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.row = []
        self.enabled = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        if tag == "td":
            self.in_cell = True
            self.row.append("")

    def handle_data(self, data):
        if self.in_cell:
            self.row[-1] += data

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_cell = False
        if tag == "tr" and len(self.row) >= 4 and self.row[3] == "Enabled":
            self.enabled.append(self.row[0])


def mount(*args):
    subprocess.run(["mount", *args], check=True)


def atomic_replace(path, value):
    candidate = path.with_suffix(".candidate")
    candidate.write_text(value, encoding="utf-8")
    candidate.replace(path)


async def exercise(root, extras):
    repo = Path.cwd()
    sys.path[:0] = [str(repo / "src"), str(repo / "console/src"), str(repo / "tools")]
    os.environ.clear()
    state = root / "state"
    source = root / "registry-only"
    scoped = root / "mounted-registry-only"
    auth = root / "auth"
    for path in (state, source, scoped, auth):
        path.mkdir()
    os.environ["UI_DATA"] = str(auth)
    os.environ["OPERATOR_POLICY_DB"] = str(state / "policy.sqlite")

    from gateway import GatewayConfig, create_app
    import router_ui
    import keeper

    current = json.loads((repo / "src/registry.json").read_bytes())
    modeled_old = json.loads(json.dumps(current))
    sample = next(m for m in current["models"] if m.get("enabled", True))
    for number in range(extras):
        route = f"staging-only-{number}"
        modeled_old["models"].append({**sample, "id": route, "model": route, "enabled": True})

    registry = source / "registry.json"
    atomic_replace(registry, json.dumps(modeled_old))
    old_mount = root / "legacy.json"
    old_mount.touch()
    mount("--bind", str(registry), str(old_mount))
    mount("-o", "remount,bind,ro", str(old_mount))
    mount("--bind", str(source), str(scoped))
    mount("-o", "remount,bind,ro", str(scoped))

    staging_clients = state / "clients.json"
    staging_clients.write_text('{"clients":[]}')
    (state / "quota-private-marker").touch()

    def forbidden(request):
        raise AssertionError("Unexpected provider call")

    app = create_app(GatewayConfig(
        state_dir=state, registry_path=registry, registry_watch_seconds=0,
        sidecar_url=None, provider_keys={},
    ), upstream_transport=httpx.MockTransport(forbidden))

    async def rendered_enabled(console, path):
        def inventory_path(parent, filename):
            assert parent == "/inventory" and filename == "registry.json"
            return path

        with patch.object(router_ui, "Path", inventory_path):
            response = await console.get("/models")
        assert response.status_code == 200
        parser = EnabledRows()
        parser.feed(response.text)
        return parser.enabled

    async def gateway_enabled(gateway):
        response = await gateway.get("/v1/models")
        assert response.status_code == 200
        return [m["id"] for m in response.json()["data"] if m["owned_by"] != "sovereign-router"]

    try:
        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway.invalid") as gateway,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=router_ui.app, raise_app_exceptions=False), base_url=router_ui.origin) as console,
        ):
            assert (await console.get("/models")).status_code == 303
            response = await console.post(
                "/login",
                data={"username": "jordan", "password": (auth / "initial-password").read_text().strip()},
                headers={"Origin": router_ui.origin},
            )
            assert response.status_code == 303 and response.headers["location"] == "/"
            previous = await gateway_enabled(gateway)
            assert len(previous) == 105 + extras
            assert await rendered_enabled(console, old_mount) == previous
            assert await rendered_enabled(console, scoped / "registry.json") == previous

            atomic_replace(registry, json.dumps(current))
            updated = await gateway_enabled(gateway)
            assert len(updated) == 105
            assert len(set(previous) - set(updated)) == extras
            assert await rendered_enabled(console, old_mount) == previous
            assert await rendered_enabled(console, scoped / "registry.json") == updated
            assert old_mount.stat().st_ino != registry.stat().st_ino
            assert (scoped / "registry.json").stat().st_ino == registry.stat().st_ino
            assert sorted(p.name for p in scoped.iterdir()) == ["registry.json"]
            try:
                (scoped / "write-test").touch()
            except OSError as exc:
                import errno

                assert exc.errno == errno.EROFS
            else:
                raise AssertionError("Staging console mount accepts writes")
            print(f"PASS: atomic replace produces a {extras}-route gap on a file bind")
            print("PASS: scoped read-only directory shows the same 105 enabled IDs in order")

            atomic_replace(registry, "invalid JSON")
            assert await gateway_enabled(gateway) == updated
            with patch.object(router_ui, "Path", return_value=scoped / "registry.json"):
                assert (await console.get("/models")).status_code == 500
            atomic_replace(registry, json.dumps(current))
            with patch.multiple(keeper, REGISTRY=registry, DATA=root / "keeper", ATOMIC_REGISTRY=True):
                keeper.update_registry(lambda models: models.extend(modeled_old["models"][len(current["models"]):]))
            assert await gateway_enabled(gateway) == previous
            assert await rendered_enabled(console, scoped / "registry.json") == previous
            print("PASS: gateway preserves last valid registry, both views recover after the keeper atomically restores the staged routes")
            print("KNOWN: console returns 500 while the published registry JSON is invalid")
    finally:
        await app.state.http.aclose()
        router_ui.db.close()
        for path in (scoped, old_mount):
            subprocess.run(["umount", str(path)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extras", type=int, choices=(9, 11), default=11)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="router-registry-staging-") as temp:
        asyncio.run(exercise(Path(temp), args.extras))
