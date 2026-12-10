# VM103 operator console transfer, December 8, 2026

Private operational prerequisites: existing VM103, local image registry, live provider credentials, gateway registry/client config files, the existing port 6086 allocation, and console-data/discovery-output volumes. Production uses Portainer endpoint 8, stack 19, project name sovereign-router-console. Use the stack update action with the existing environment; recreating under a new project name allocates new volumes. The exact Compose export is the deployment authority. Both decoded Python files correspond byte-for-byte to its embedded sources. evidence/nginx.running.conf was read from the existing proxy, not installed by this package.

## Reproduce transfer checks

From the bundle root:

```sh
sha256sum -c SHA256SUMS
python3 tests/verify_bundle.py
docker compose -p sovereign-router-console -f deploy/compose.yaml config --quiet
```

From VM103 with Docker access, the following test logs in, opens protected pages and revokes only its own session. The bootstrap file must still correspond to the current account.

```sh
docker exec -i sovereign-router-console python - < tests/public_smoke.py
```

For independent anonymous HTTPS checks:

```sh
curl -sS -o /dev/null -D - https://router.launchcollective.org/
curl -sS -o /dev/null -D - https://router.launchcollective.org/login
curl -sS -o /dev/null -D - 'https://router.launchcollective.org/review?provider=mistral'
```

Expected: 303 to /login, 200 with same-origin referrer policy, then 303 to /login. Browser regression: open the HTTPS login page freshly, submit a deliberate invalid password once, expect “Sign-in failed”; then authorize a valid login, confirm dashboard counters and sign out. Do not record the password.

## Deployment and rollback order

1. Export the current Portainer stack and capture its hash. Verify image availability, mounts and current volumes on endpoint 8. The hostname, image repository and host paths here are installation-specific.
2. Use the existing stack's editor/update operation with the complete deploy/compose.yaml, preserving environment and project identity. The stack includes the discovery init and one-shot job. Do not assume every stack update reruns an already-completed job.
3. Wait for console health, verify discovery-init and discovery exit status, then compare review.json timestamp and counts. Re-run HTTPS checks.
4. Cloudflare shared tunnel launchcollective, published application router.launchcollective.org, service http://192.168.0.166:6086, no path filter. Confirm external login in a browser.
5. If the UI fails, edit only that hostname's service to http_status:503. Restore the captured prior stack definition, keep both volumes, rerun validation and restore the origin when verified. Avoid changing the sovrouter API route or the shared connector.

## File index and suggested commits

| Path | Commit message |
|---|---|
| deploy/compose.yaml | chore(deploy): checkpoint exact VM103 console and discovery stack |
| src/router_ui.py | feat(console): capture authenticated dashboard and route-review interface |
| src/discovery.py | feat(discovery): preserve account and anonymous catalog comparison job |
| evidence/nginx.running.conf | docs(network): capture effective existing gateway proxy configuration |
| evidence/runtime.txt | docs(runtime): record Python build and installed distribution versions |
| evidence/discovery-counts.json | docs(discovery): record provider counts and negative results |
| evidence/review.json | docs(discovery): preserve individual candidate evidence |
| tests/verify_bundle.py | test(transfer): verify source parity and discovery accounting |
| tests/public_smoke.py | test(console): exercise public authentication and current UI |
| SHA256SUMS | chore(transfer): record per-file integrity |
| README.md | docs(ops): document verification, deployment and rollback order |

No separate dependency installation occurred in this stack. The installed dependency inventory is evidence/runtime.txt. Standard library discovery and FastAPI/Uvicorn reuse the gateway image. The console SQL schema and CSRF/session implementation are embedded in src/router_ui.py. No n8n definition, model weights, private registry image layers or production keys are included.
