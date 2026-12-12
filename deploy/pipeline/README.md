# Release pipeline (GHCR + sr-deploy)

Chosen 2026-12-12 (option A in the project's `pipeline/deployment-pipeline-options.md`).

## Flow
1. A merge to `main` runs `.github/workflows/release.yml`: tests, then builds the gateway and the console
   (console built `FROM` the gateway digest of the same commit) and pushes them to GHCR as `sha-<7>`.
   The job summary and the `release-manifest` artifact list the immutable digests (`release.env`).
2. On VM103 (as root, or through the approved maintenance SSH command):
   - `sr-deploy status` shows running images and any drift from the last applied release.
   - `sr-deploy apply sha-1234567` (or `apply release.env`) pulls both images, **backs up**
     (`state.tgz`, `clients.json`, `registry.json`, current compose config, current image refs) into
     `$SR_ROOT/releases/<stamp>/`, deploys the **gateway first**, waits for healthy, deploys the console,
     then runs the checks. Any failure redeploys the previous images and exits 2.
   - `sr-deploy rollback` redeploys the images recorded before the last applied release.
3. `clients.json` and `registry.json` are state. A deploy never overwrites them; rollback never restores
   them automatically (operators may have changed them since). The script prints the one-line restore command.

## Health gate
Gateway container healthy and `GATEWAY_HEALTH_URL` answers, then optional `SR_NGINX_TEST_CMD` and
`SR_SMOKE_CMD` (one request per client family), then console container healthy and login page answers.

## One-time setup (not done yet)
1. Make the two GHCR packages public (Package settings, Change visibility) after the first workflow run.
2. Capture live state on VM103, read-only, and send the output back so the compose files in this repo can
   be replaced by the real set:
       cd /root/sovereign-router-v05/deploy && ls -la
       docker inspect sovereign-router-v05-gateway --format '{{.Config.Image}} {{.Image}}'
       docker compose -p sovereign-router-v05 -f docker-compose.v05.yml -f docker-compose.override.yml -f operator-policy.override.yml config > /tmp/gateway.compose.live.yml
       docker inspect sovereign-router-console --format '{{.Config.Image}}'
   plus the Portainer stack 19 file (Stacks, sovereign-router-console, Editor).
3. Install: `install -m 755 deploy/pipeline/sr-deploy /usr/local/sbin/sr-deploy`, copy `sr-deploy.conf.example`
   to `/etc/sr-deploy.conf` and fill it in. Allow-list `sr-deploy status|apply|rollback` in the maintenance SSH.
4. Dry run: `sr-deploy status`, then apply the release that matches what already runs.

## Known gaps
- The release manifest is a workflow artifact, not yet committed to git; `sr-deploy` records each applied
  release under `releases/`. Committing it (manifest PR) is a follow-up once the baseline is captured.
- Console deploy uses `docker compose` with the saved stack file under project name `CONSOLE_PROJECT`;
  confirm in the dry run that Portainer still shows stack 19 as healthy.
- Tests use fake docker/curl (`tests/test_sr_deploy.py`); the first real run is the dry run above.
