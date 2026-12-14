# VM103 release runbook (first deploy of the pipeline and PRs 56 to 62)

Everything the repo can do is done. These are the steps that need the owner's hands, in order. Each is one command or one click.

## A. GitHub (2 minutes)
1. Merge is already done. Open Actions > "Release images" and confirm the latest run on `main` is green.
2. For each of the two packages, `sovereign-router` and `sovereign-router-console`: Packages > Package settings > Change visibility > Public.
   (Skip if you prefer private; then `docker login ghcr.io` on VM103 with a read-only token is needed instead.)
3. Note the release tag, `sha-<7 characters of the merge commit>`, from the run summary.

## B. VM103, read-only capture (as root)
    cd /root && git clone https://github.com/jmason84/SovereignRouter.git sr-src && cd sr-src
    deploy/pipeline/capture-baseline
Send back the `.tgz` it prints. Also copy the Portainer stack 19 file (Stacks > sovereign-router-console > Editor), removing secrets.

## C. VM103, install (as root, once)
Why this differs from the generic setup: the live router is not the stock image. The gateway bind-mounts
`releases/hermes-exclusion-live-76508f1/gateway.py` over the image's `gateway.py`, and the console and keeper
bind-mount cutover copies of `router_ui.py`, `keeper.py` and `discovery.py`. A bind mount wins over the image, so
a new image alone changes nothing. The cutover registry support those copies carried (registry in
`state/registry-cutover-d543c27e/store`, `SOVEREIGN_REGISTRY_PATH`, `UI_REGISTRY_DIR`, atomic keeper writes) is now in main.

1. `deploy/pipeline/install`, then `cp deploy/pipeline/sr-deploy.conf.vm103 /etc/sr-deploy.conf; chmod 600 /etc/sr-deploy.conf`.
   It is already filled in for VM103 (gateway only to start; the console line is commented).
2. Smoke keys: `install -m 600 /dev/null /etc/sr-smoke.keys`, then `echo 'hermes=<hermes client key>' >> /etc/sr-smoke.keys`
   (one `name=key` line per client family; the key is read by the script and never printed).
3. `/etc/sr-deploy.conf` is mode 600, so run `sudo sr-deploy ...` (as `jordan` it says Permission denied; that is expected). Allow-list in the maintenance SSH exactly: `sr-deploy status`, `sr-deploy apply <release>`, `sr-deploy rollback`.

## D. Dry run, then the real release
Gateway first, console second, with a pause between them.
1. `sr-deploy status`, then `sr-deploy apply sha-0a23b3a`. With the old `gateway.py` mount still in place this swaps the image but
   still runs the old gateway code: a harmless rehearsal of backup, health gate and rollback. Run `sr-deploy rollback`
   once to prove the way back, then apply again.
2. Real gateway release: `cp docker-compose.override.yml docker-compose.override.yml.bak`, delete only the line mounting
   `.../releases/hermes-exclusion-live-76508f1/gateway.py:/app/gateway.py:ro`, keep every other line (especially the
   `/registry` mount and `SOVEREIGN_REGISTRY_PATH`), then `sr-deploy apply <release that contains the registry-path change>`.
   Check `curl -s http://192.168.0.166:6075/health` shows the new version and the same `registry_models` count as before (170 at last count).
   If the count differs, `sr-deploy rollback` at once: the gateway is reading the wrong registry file.
3. Console: first look at `state/registry-cutover-d543c27e/code/keeper-launch.py` (the keeper entrypoint, not in the repo) and
   confirm it only wraps `keeper.py`. Then `cp deploy/pipeline/console-stack.vm103.yml /root/sovereign-router-v05/deploy/console-stack.yml`,
   uncomment `CONSOLE_COMPOSE_FILE=` in `/etc/sr-deploy.conf` and apply again. Portainer will still show stack 19 (same project name).
After the release, in the console: Health, Help, Clients (Add a client), Providers; Settings > Two-step sign-in and Read-only viewer are optional.

## E. Owner decisions the repo cannot make
- The **paseo** client: lanes, premium yes or no, daily target in USD (alert only). Console > Clients > Add a client, or tell me the three values.
- `registry.json` rule: recommended, the live file is state (backed up every deploy, never overwritten); the repo copy is only a seed.
- Confirm VM103 can reach `ghcr.io` over HTTPS (the capture prints the HTTP code) and has disk for 2 to 3 old image generations (the capture prints `df`).

## Rollback
`sr-deploy rollback` redeploys the images recorded before the last apply. `clients.json` and `registry.json` are never restored
automatically; the script prints the one-line restore command if you need it.
