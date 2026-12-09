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
   `docker build -t 192.168.0.28:5000/sovereign-router-console:<sha7> . && docker push ...`
2. Back up the current stack file, replace `IMAGE_TAG` in `deploy/compose.yaml`, update the stack.
3. Rollback: put the backed-up stack file back. Volumes are unchanged.

Tests: `python -m pytest tests/test_console.py`.
