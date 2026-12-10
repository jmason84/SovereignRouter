# Gateway v0.15.0 deployment • December 9, 2026 (Mountain Time)

Decision J-2 ruled yes by the owner. Behaviour: `docs/FAILOVER.md`.

## What was deployed

Image `sovereign-router:v0.15.0`, built on the running `policy-a29c0654`
gateway image by replacing `gateway.py` and `pools.py` with the files at commit
542142a (checksums verified on the host). The operator-policy changes from
issue #42 are kept. Console containers were not changed.

## Verification

- Test suite: 1,239 passed.
- `/health`: version 0.15.0, classifier ok, `breaker.enforced` true.
- 16 live requests through a test client (4 pinned to routes with a failure
  history, 12 `auto`): all returned 200.
- The Cloudflare free pool answered 429; route rows then show its six routes
  skipped as `circuit_open:pool`. Seven entries were resting after the run.
- No tracebacks in the gateway log.

## Rollback

Fastest: add `SOVEREIGN_BREAKER_ENFORCE: "0"` under the gateway `environment`
in `deploy/operator-policy.override.yml` and recreate it with the command below.

Previous image: copy
`/root/sovereign-router-v05/releases/breaker-542142a/operator-policy.override.yml.before`
back over `deploy/operator-policy.override.yml`, then:

    cd /root/sovereign-router-v05/deploy
    docker compose -p sovereign-router-v05 -f docker-compose.v05.yml -f docker-compose.override.yml -f operator-policy.override.yml up -d --no-deps --no-build gateway

Validate and reload nginx afterwards. Note: the gateway image tag now lives in
`operator-policy.override.yml`. Leaving that file out of the command, as the
issue #42 record describes, now goes back to v0.14.0.

## Observed, not changed

The live registry holds 170 entries (105 enabled) after a catalog import by
other work the same day. Check that `src/registry.json` matches it.
