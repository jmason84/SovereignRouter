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

## One-time setup (not done yet; needs the owner's hands on VM103 and GitHub)
Everything below is scripted so each step is one command. Full step-by-step: `deploy/pipeline/RUNBOOK.md`.
1. Make the two GHCR packages public after the first workflow run (GitHub > Packages > each package > Package settings >
   Change visibility). Public packages need no credentials on VM103.
2. On VM103, as root, from a checkout of this repo: `deploy/pipeline/capture-baseline`. It is read-only, redacts secrets and
   writes `/root/sr-baseline-<stamp>.tgz`; send that file back so the repo compose files can be replaced by the real set.
   Also copy the Portainer stack 19 file by hand (Stacks > sovereign-router-console > Editor, secrets removed).
3. `deploy/pipeline/install` puts `sr-deploy` and `sr-smoke` in `/usr/local/sbin` and creates `/etc/sr-deploy.conf` (mode 600)
   from the example without overwriting an existing one. Fill the config from the baseline. Allow-list exactly
   `sr-deploy status`, `sr-deploy apply <release>` and `sr-deploy rollback` in the maintenance SSH.
4. Smoke check: create `/etc/sr-smoke.keys` (mode 600, root only, lines `name=client-key`, one per client family) and set
   `SR_SMOKE_CMD=/usr/local/sbin/sr-smoke`. It calls `/v1/shadow` (no model call, no spend) and `/health`.
5. Dry run: `sr-deploy status`, then `sr-deploy apply` of the release that matches what already runs.

## Known gaps
- The release manifest is a workflow artifact, not yet committed to git; `sr-deploy` records each applied
  release under `releases/`. Committing it (manifest PR) is a follow-up once the baseline is captured.
- Console deploy uses `docker compose` with the saved stack file under project name `CONSOLE_PROJECT`;
  confirm in the dry run that Portainer still shows stack 19 as healthy.
- Tests use fake docker/curl (`tests/test_sr_deploy.py`); the first real run is the dry run above.
