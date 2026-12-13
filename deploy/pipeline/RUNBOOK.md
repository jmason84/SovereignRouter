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
    deploy/pipeline/install
    nano /etc/sr-deploy.conf          # fill from the capture (compose file list, console stack file, health URLs)
    install -m 600 /dev/null /etc/sr-smoke.keys   # then add one line per client family: name=client-key
    echo 'SR_SMOKE_CMD=/usr/local/sbin/sr-smoke' >> /etc/sr-deploy.conf
Allow-list in the maintenance SSH exactly: `sr-deploy status`, `sr-deploy apply <release>`, `sr-deploy rollback`.

## D. Dry run, then the real release
    sr-deploy status
    sr-deploy apply sha-<what already runs>      # proves backup, health gate and rollback path with no change
    sr-deploy apply sha-<new release>            # gateway first, then console; failure rolls back by itself
    sr-deploy status
After the real release, in the console: Health (all routes), Help (checklist), Providers > Remove a provider (do not use it yet),
Settings > Two-step sign-in and Read-only viewer (optional).

## E. Owner decisions the repo cannot make
- The **paseo** client: lanes, premium yes or no, daily target in USD (alert only). Console > Clients > Add a client, or tell me the three values.
- `registry.json` rule: recommended, the live file is state (backed up every deploy, never overwritten); the repo copy is only a seed.
- Confirm VM103 can reach `ghcr.io` over HTTPS (the capture prints the HTTP code) and has disk for 2 to 3 old image generations (the capture prints `df`).

## Rollback
`sr-deploy rollback` redeploys the images recorded before the last apply. `clients.json` and `registry.json` are never restored
automatically; the script prints the one-line restore command if you need it.
