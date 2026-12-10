# December 10 isolated golden replay

## Result

The offline replay produced 180 HTTP 200 shadow decisions from 180 committed
synthetic fixtures. The fixture acceptance gate failed. The existing verifier
reported 49 failures without a prior fixture annotation (48 task-class
mismatches and one first-choice lane mismatch) and one annotated task-class
failure. The lane mismatch was `g16-reasoning-plan`, which selected
`public-only-free` where the historical fixture expects `paid`. No request
classified sensitive selected the public-only-free lane as its first choice.
There were zero socket connections or upstream calls.

Two clean executions at draft head
`1bd54cf4d0a0e53a65822b09c3bcb65a89df0255` and an independent control run
at main `73cf89e9476415feb9809909e5f3f39e09c0dcfc` produced byte-identical
output. These are findings against existing fixture expectations. The
prototype is outside the gateway execution path, so this is a baseline for
future integration and supplies no comparative ranker-quality result.

Against the November 15 v0.9.1 capture, 180 candidate lists, 101 first
selections, 74 task classes, and 111 difficulty levels changed. The historical
capture used a different release and operational setting. Its drift is
descriptive and does not isolate the effect of a code change.

## Reproduce

From the repository root with Python 3.12 and gateway dependencies available:

```sh
python tools/router_research/replay_golden.py . /tmp/sovereign-golden.json
sha256sum /tmp/sovereign-golden.json
```

The runner uses the existing golden padding and verification helpers, an ASGI
transport, disposable state, a hashed synthetic client fixture derived from
`src/clients.example.json`, mock provider-key availability, revision 0, and
the committed registry. It freezes the clock at 2026-12-10 20:00 UTC and
uses the local classifier and token-count fallback. A provider transport
tripwire and a socket connection tripwire abort on any attempted egress. The
script's exit code indicates execution integrity. The verifier results and
per-fixture outcomes are in the JSON.

| Evidence | SHA-256 |
| --- | --- |
| Synthetic fixture set | `0409174a9fb1c74c8daccb06e8408cb080d0c823cd6b75d4ae25290b4b897071` |
| Registry snapshot | `6f73445ae582e1414b2ff136a8ccc4ef0851a224b34f6c7407c96bafd204da2f` |
| Client template | `02fb5f6f16bde6d80031cbc9653c7f0fa9e9bf0c98cff1b7fcae55f5ef01d532` |
| Replay JSON | `991bfc3f8a31d44b8e05cd1407907822cc2281d10f9d55a91984f50fe4d32461` |

## Read-only release reconciliation

The [deployment record](../../ops/handoffs/2026-12-09/breaker-v0.15.0-deployment.md)
identifies `542142a6a69ecd86968b01c8a25d0c3da3560d8a` as the provenance
for the `gateway.py` and `pools.py` files layered onto the prior policy
image. Both checkout files match that commit byte for byte. The running image
has no OCI revision label. The deployment record supplies file-level source
provenance for the layered image.

The gateway's live catalog returned 105 enabled IDs plus six aliases. The 105
IDs matched the pinned repository registry in order. The console displayed a
different inventory. Private operational evidence and the usage snapshot are
in the Drive handoff. No production deployment, policy write, or inference
request was performed for this verification.
