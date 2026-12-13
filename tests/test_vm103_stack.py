"""The VM103 console stack and config shipped in deploy/pipeline stay consistent with the live capture and with sr-deploy."""
from pathlib import Path

import yaml

PIPE = Path(__file__).resolve().parents[1] / "deploy" / "pipeline"
STACK = yaml.safe_load((PIPE / "console-stack.vm103.yml").read_text())


def mounts(service):
    return [v if isinstance(v, str) else v["source"] for v in STACK["services"][service].get("volumes", [])]


def test_every_service_uses_the_release_image_and_never_pulls_at_start():
    for name, svc in STACK["services"].items():
        assert svc["image"] == "${CONSOLE_IMAGE:?set by sr-deploy}", name
        assert svc["pull_policy"] == "never", name


def test_no_bind_mount_shadows_the_release_code():
    for name in STACK["services"]:
        for m in mounts(name):
            assert not m.endswith(("router_ui-openrouter-catalog.py:/console/router_ui.py:ro",)), m
            target = m.split(":")[1] if ":" in m else ""
            assert target not in ("/console/router_ui.py", "/console/keeper.py", "/console/discovery.py"), m
    # the one deliberate exception: the launcher that is not in the repo
    assert any(m.split(":")[1] == "/console/keeper-launch.py" for m in mounts("keeper"))


def test_clientwriter_is_wired_to_the_console_and_the_gateway_network():
    assert "clientwriter" in STACK["services"] and "clientwriter-socket" in STACK["volumes"]
    assert any(m.startswith("clientwriter-socket:/run/clientwriter") for m in mounts("console"))
    assert STACK["services"]["clientwriter"]["networks"] == ["router-internal"]
    assert STACK["services"]["clientwriter"]["user"] == "0:0"


def test_registry_layout_matches_the_live_cutover():
    console = STACK["services"]["console"]
    assert console["environment"]["UI_REGISTRY_DIR"] == "/registry"
    keeper = STACK["services"]["keeper"]["environment"]
    assert keeper["KEEPER_REGISTRY"] == "/registry/registry.json" and keeper["KEEPER_ATOMIC_REGISTRY"] == "1"
    assert any(m.endswith("/store:/registry:rw") for m in mounts("keeper"))
    assert any(m.endswith("/store:/registry:ro") for m in mounts("console"))


def test_ports_and_hardening_are_as_captured():
    console = STACK["services"]["console"]
    assert console["ports"] == ["192.168.0.166:6086:8080"]
    for name in ("console", "keywriter", "keeper", "grader", "clientwriter"):
        svc = STACK["services"][name]
        assert svc["read_only"] is True and svc["cap_drop"] == ["ALL"] and "no-new-privileges:true" in svc["security_opt"], name


def test_conf_names_the_portainer_project_and_leaves_console_off_for_the_first_run():
    text = (PIPE / "sr-deploy.conf.vm103").read_text()
    lines = [l for l in text.splitlines() if l and not l.startswith("#")]
    assert "CONSOLE_PROJECT=sovereign-router-console" in lines and "CONSOLE_COMPOSE_FILE=" in lines
    assert any(l.startswith("GATEWAY_COMPOSE_FILES=") and "operator-policy.override.yml" in l for l in lines)
