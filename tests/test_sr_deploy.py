"""sr-deploy against fake docker/curl binaries: apply, health-failure rollback, manual rollback."""
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "pipeline" / "sr-deploy"
OLD_G = "ghcr.io/x/gw@sha256:" + "a" * 64
OLD_C = "ghcr.io/x/con@sha256:" + "b" * 64
NEW_G = "ghcr.io/x/gw@sha256:" + "c" * 64
NEW_C = "ghcr.io/x/con@sha256:" + "d" * 64

FAKE_DOCKER = r'''#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$1" in
  inspect)
    case "$3" in
      '{{.Config.Image}}') [ "$4" = gw ] && cat "$FAKE_DIR/gw.image" || cat "$FAKE_DIR/con.image" ;;
      '{{.State.Health.Status}}') cat "$FAKE_DIR/health.$4" 2>/dev/null || echo healthy ;;
    esac ;;
  compose)
    if [[ "$*" == *" up "* ]]; then
      if [[ "$*" == *"gateway.image.override"* ]]; then
        f=$(printf '%s\n' "$@" | grep gateway.image.override); echo "$(grep -o 'image: .*' "$f" | cut -d' ' -f2)" > "$FAKE_DIR/gw.image"
      else echo "$CONSOLE_IMAGE" > "$FAKE_DIR/con.image"; fi
      if [[ "$*" == *"gateway.image.override"* ]]; then
        if [ -f "$FAKE_DIR/fail.gw.up" ] && [ "$(cat "$FAKE_DIR/gw.image")" = "$NEW_G" ]; then exit 1; fi
      else
        if [ -f "$FAKE_DIR/fail.con.up" ]; then rm "$FAKE_DIR/fail.con.up"; exit 1; fi
        if [ -f "$FAKE_DIR/bad.console" ]; then echo unhealthy > "$FAKE_DIR/health.con"; fi
      fi
      # new gateway image is unhealthy when the test says so
      if [ -f "$FAKE_DIR/bad.gateway" ] && [ "$(cat "$FAKE_DIR/gw.image")" = "$NEW_G" ]; then echo unhealthy > "$FAKE_DIR/health.gw"; else echo healthy > "$FAKE_DIR/health.gw"; fi
    fi ;;
  pull) ;;
  image) echo "$FAKE_PULL_DIGEST" ;;
esac
exit 0
'''


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "sr"
    (root / "state").mkdir(parents=True)
    (root / "state" / "clients.json").write_text("{}")
    (root / "state" / "registry.json").write_text("[]")
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "gw.image").write_text(OLD_G)
    (fake / "con.image").write_text(OLD_C)
    (fake / "docker").write_text(FAKE_DOCKER)
    (fake / "docker").chmod(0o755)
    (fake / "curl").write_text("#!/bin/sh\nexit 0\n")
    (fake / "curl").chmod(0o755)
    conf = tmp_path / "sr.conf"
    con = tmp_path / "console.yaml"
    con.write_text("services: {}\n")
    conf.write_text(
        f'SR_ROOT={root}\nGATEWAY_CONTAINER=gw\nCONSOLE_CONTAINER=con\n'
        f'GATEWAY_COMPOSE_FILES="{root}/a.yml"\nCONSOLE_COMPOSE_FILE={con}\nCONSOLE_PROJECT=cp\n'
        'HEALTH_WAIT_S=2\nHEALTH_POLL_S=1\n'
    )
    release = tmp_path / "release.env"
    release.write_text(f"SOURCE_SHA=abc\nRELEASE_TAG=sha-abc1234\nGATEWAY_IMAGE={NEW_G}\nCONSOLE_IMAGE={NEW_C}\n")
    e = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", SR_CONF=str(conf), FAKE_DIR=str(fake),
             FAKE_LOG=str(tmp_path / "log"), NEW_G=NEW_G)
    return e, fake, release, root


def run(env, *args, stamp="1"):
    e = dict(env[0], SR_STAMP=stamp)
    return subprocess.run([str(SCRIPT), *args], env=e, capture_output=True, text=True)


def test_apply_ok_records_release_and_backup(env):
    e, fake, release, root = env
    e["CONSOLE_IMAGE"] = NEW_C
    r = run((e,), "apply", str(release))
    assert r.returncode == 0, r.stdout + r.stderr
    rel = root / "releases" / "1"
    assert (rel / "state.tgz").exists() and (rel / "clients.json.before").exists()
    assert "GATEWAY_IMAGE=" + OLD_G in (rel / "previous.env").read_text()
    assert (rel / "status").read_text().strip() == "applied"
    assert (fake / "gw.image").read_text().strip() == NEW_G


def test_failed_health_rolls_back_to_previous_images(env):
    e, fake, release, root = env
    e["CONSOLE_IMAGE"] = NEW_C
    (fake / "bad.gateway").write_text("")
    r = run((e,), "apply", str(release))
    assert r.returncode == 2
    assert "ROLLBACK" in r.stdout
    assert (fake / "gw.image").read_text().strip() == OLD_G
    assert (root / "releases" / "1" / "status").read_text().strip() == "rolled-back"


def test_manual_rollback_after_apply(env):
    e, fake, release, root = env
    e["CONSOLE_IMAGE"] = NEW_C
    assert run((e,), "apply", str(release)).returncode == 0
    e["CONSOLE_IMAGE"] = OLD_C
    r = run((e,), "rollback", stamp="2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (fake / "gw.image").read_text().strip() == OLD_G


@pytest.mark.parametrize("failed_service", ["gw", "con"])
def test_compose_up_error_restores_both_images(env, failed_service):
    e, fake, release, root = env
    (fake / f"fail.{failed_service}.up").touch()
    r = run((e,), "apply", str(release))
    assert r.returncode == 2, r.stdout + r.stderr
    assert (fake / "gw.image").read_text().strip() == OLD_G
    assert (fake / "con.image").read_text().strip() == OLD_C
    assert (root / "releases" / "1" / "status").read_text().strip() == "rolled-back"


def test_manual_rollback_reports_failed_health(env):
    e, fake, release, root = env
    assert run((e,), "apply", str(release)).returncode == 0
    (fake / "bad.console").touch()
    r = run((e,), "rollback")
    assert r.returncode == 2, r.stdout + r.stderr
    assert (root / "releases" / "1" / "status").read_text().strip() == "rollback-failed"



def test_rejects_unpinned_images(env):
    e, fake, release, root = env
    release.write_text("GATEWAY_IMAGE=ghcr.io/x/gw:latest\nCONSOLE_IMAGE=ghcr.io/x/con:latest\n")
    r = run((e,), "apply", str(release))
    assert r.returncode == 1 and "pinned by digest" in r.stdout


def test_status_reports_drift(env):
    e, fake, release, root = env
    e["CONSOLE_IMAGE"] = NEW_C
    assert run((e,), "apply", str(release)).returncode == 0
    (fake / "gw.image").write_text(OLD_G)
    r = run((e,), "status")
    assert r.returncode == 1 and "DRIFT gateway" in r.stdout


def test_status_ignores_hand_made_folders_in_releases(env):
    """VM103 keeps releases/hermes-exclusion-live-76508f1/ (a gateway.py), which sorts after every timestamp."""
    e, fake, release, root = env
    (root / "releases" / "hermes-exclusion-live-76508f1").mkdir(parents=True)
    assert "no recorded release" in run((e,), "status").stdout
    e["CONSOLE_IMAGE"] = NEW_C
    assert run((e,), "apply", str(release)).returncode == 0
    r = run((e,), "status")
    assert r.returncode == 0 and "last release:    sha-abc1234" in r.stdout and "no drift" in r.stdout


# ---------------------------------------------------------------- capture-baseline, install, smoke
PIPE = SCRIPT.parent
SECRET = "sk-live-VERYSECRETVALUE123456"


def test_capture_baseline_is_read_only_and_redacts(tmp_path):
    root = tmp_path / "sr"
    (root / "deploy").mkdir(parents=True)
    (root / "state").mkdir()
    (root / "state" / "clients.json").write_text('{"hermes":"' + SECRET + '"}')
    (root / "deploy" / "docker-compose.v05.yml").write_text(
        f"services:\n  gateway:\n    image: x:1\n    environment:\n      OPENROUTER_API_KEY: {SECRET}\n      ADMIN_TOKEN={SECRET}\n    ports: ['6075:6075']\n")
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "docker").write_text(
        "#!/usr/bin/env bash\necho \"docker $*\" >> \"$FAKE_LOG\"\ncase \"$1\" in compose) echo \"password: " + SECRET + "\"; echo 'image: x:1';; "
        "inspect) echo 'x:1 sha256:abc';; *) echo ok;; esac\n")
    (fake / "curl").write_text("#!/bin/sh\necho 'ghcr.io/v2/ -> HTTP 401'\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    out = tmp_path / "out"
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", SR_ROOT=str(root), OUT_DIR=str(out), STAMP="t1", FAKE_LOG=str(tmp_path / "log"))
    done = subprocess.run([str(PIPE / "capture-baseline")], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    tgz = out / "sr-baseline-t1.tgz"
    assert tgz.exists() and oct(tgz.stat().st_mode & 0o777) == "0o600"
    import tarfile
    with tarfile.open(tgz) as t:
        text = "\n".join(t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile())
        names = [m.name for m in t.getmembers()]
    assert SECRET not in text and "<redacted>" in text
    assert any(n.endswith("gateway.compose.live.yml") for n in names) and any(n.endswith("docker-compose.v05.yml") for n in names)
    assert not any("clients.json" in n and n.endswith("clients.json") for n in names)  # listing only, never contents
    calls = (tmp_path / "log").read_text()
    assert not any(w in calls for w in (" up", " down", " restart", " rm ", " stop", " pull", " exec"))


def test_install_is_idempotent_and_keeps_an_existing_config(tmp_path):
    env = dict(os.environ, PREFIX=str(tmp_path / "bin"), ETC=str(tmp_path / "etc"))
    (tmp_path / "etc").mkdir()
    first = subprocess.run([str(PIPE / "install")], env=env, capture_output=True, text=True)
    assert first.returncode == 0 and (tmp_path / "bin" / "sr-deploy").exists()
    conf = tmp_path / "etc" / "sr-deploy.conf"
    assert oct(conf.stat().st_mode & 0o777) == "0o600"
    conf.write_text("SR_ROOT=/mine\n")
    second = subprocess.run([str(PIPE / "install")], env=env, capture_output=True, text=True)
    assert "left as it is" in second.stdout and conf.read_text() == "SR_ROOT=/mine\n"
    assert "sr-deploy rollback" in second.stdout


def smoke(tmp_path, codes, keys="hermes=k1\nn8n=k2\n", mode=0o600):
    fake = tmp_path / "fake"
    fake.mkdir(exist_ok=True)
    (fake / "curl").write_text("#!/bin/bash\nargs=\"$*\"\ncase \"$args\" in *health*) echo " + codes["health"] + ";; *k1*) echo " + codes["k1"] + ";; *) echo " + codes["k2"] + ";; esac\n")
    (fake / "curl").chmod(0o755)
    keyfile = tmp_path / "keys"
    keyfile.write_text(keys)
    keyfile.chmod(mode)
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", SR_SMOKE_KEYS_FILE=str(keyfile))
    return subprocess.run([str(PIPE / "smoke.sh")], env=env, capture_output=True, text=True)


def test_smoke_passes_only_when_every_call_is_200(tmp_path):
    ok = smoke(tmp_path, {"health": "200", "k1": "200", "k2": "200"})
    assert ok.returncode == 0 and "hermes: 200" in ok.stdout and "k1" not in ok.stdout
    assert smoke(tmp_path, {"health": "200", "k1": "200", "k2": "401"}).returncode == 1
    assert smoke(tmp_path, {"health": "503", "k1": "200", "k2": "200"}).returncode == 1


def test_smoke_refuses_a_loose_or_empty_keys_file(tmp_path):
    assert smoke(tmp_path, {"health": "200", "k1": "200", "k2": "200"}, mode=0o644).returncode == 1
    assert smoke(tmp_path, {"health": "200", "k1": "200", "k2": "200"}, keys="").returncode == 1
