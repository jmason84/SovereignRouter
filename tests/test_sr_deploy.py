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
