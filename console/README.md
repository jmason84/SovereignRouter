# Operator console

Live at router.launchcollective.org (Portainer endpoint 8, stack `sovereign-router-console`).
Its own sign-in is the access control (owner ruling 2026-12-09: no Cloudflare Access).
This directory supersedes the embedded sources in `ops/handoffs/2026-12-08/`, which stay as a record.

## Settings

- **API keys**: saves `<provider>.key` (mode 600, uid 10001) in the router secrets directory.
  Asks for the console password again. A saved key is never shown; the page lists length,
  fingerprint and change time. The replaced key is kept as `<provider>.key.prev` for one undo.
- Only `keywriter` mounts the secrets read-write. The console reaches it over a Unix socket.
- Applying a key needs the router admin key (typed, forwarded once, not stored) or a router restart.
- **Console password**: change it. Recovery if lost: remove the `account` row in `auth.sqlite`
  on the `console-data` volume and restart; a new `/data/initial-password` is generated.

## Deploy

1. On VM103, from this directory at the reviewed commit:
   `docker build -t 192.168.0.28:5000/sovereign-router-console:<sha7> .`
   The image stays local (`pull_policy: never`): on 2026-12-09 the push to the LAN
   registry failed certificate verification from VM103.
2. Set that tag in `deploy/compose.yaml` and update the stack with it.
3. Rollback: the stack file before this change is `ops/handoffs/2026-12-08/deploy/compose.yaml`.
   Volumes are unchanged.

Tests: `python -m pytest tests/test_console.py`.

## Model keeper (added 2026-12-09, owner go)

`keeper.py` runs daily at 03:20 (America/Denver), and once at start if the day's
run has not happened:

1. Scans every provider (`discovery.py`).
2. Re-tests enabled routes expiring within 7 days. Paid re-tests stop at about
   $1 a day. Hand-set chat/code/reasoning scores are not overwritten; the new
   measurements are shown on the New models page.
3. Tests up to 12 new free models. One that scores chat 3 or better is added to
   `public-only-free` with `public_data_only` (gateway v0.14.0), so it never
   receives internal or sensitive requests.
4. Lists paid models on the New models page. Ticked models (console password
   required) are tested and added to `paid`, excluded from sensitive traffic.

It writes the live registry in place (backups in the `keeper-data` volume) and
the gateway picks the change up within seconds. `src/registry.json` in this
repository is therefore a starting set, not the live list. Model-written code is
graded by `grader.py` in a container with no network, keys or router files.

Stop it with `docker stop sovereign-router-keeper`; the router keeps running.
Switch an automatically added model off by setting `"enabled": false`.

## Operator dashboard refresh

The overview groups the live request count, token volume and exporter status into three labeled cards. Operator tools link directly to route review, the pricing calculator and observability. Navigation scrolls horizontally on narrow screens. The shared layout adds keyboard focus indicators and a horizontally scrollable table container. Implementation uses server-rendered HTML and inline CSS within the existing content security policy.

Verification: Python compilation and isolated dashboard rendering passed with populated and missing metrics. Checks covered active Overview navigation, operator tools and the logout CSRF field. The full console pytest suite requires pytest, which was unavailable in the editing environment. Authenticated browser and deployed mobile checks remain pending.

Release: base the UI change on feat/console-settings, which contains the maintained console. Follow console/README.md to build a commit-tagged console image on VM103. Record the current console image tag before updating the console service. Verify login, overview counts, navigation and logout at router.launchcollective.org on desktop and mobile. Roll back by restoring the recorded console image tag. Deployment has not been verified.

## Layout and configuration

Navigation follows `docs/productization/GUI-SPEC.md` section 1: Dashboard, Providers, Models,
Clients, Rules (`/policy`), Observability, Changes, Backup, Settings, with Route review,
Awaiting approval, Pricing and Capabilities under Tools. Changes, Backup and Capabilities are
placeholders that say what is not built yet. A status strip under the header reads the gateway
`/health` (version, alert-chain poll age, emergency level, resting routes).

Optional environment: `HEALTH_URL` (default `http://192.168.0.166:6075/health`),
`METRICS_URL` (default `http://192.168.0.166:9465/metrics`), `POLICY_SHADOW_URL`.
